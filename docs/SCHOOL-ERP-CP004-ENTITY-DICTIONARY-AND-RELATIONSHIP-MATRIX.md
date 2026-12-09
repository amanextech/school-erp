# School Management ERP — MariaDB Entity Dictionary & Relationship Matrix

**Document ID:** SCHOOL-ERP-CP004-PHYSICAL-DESIGN-SPEC-R1
**Issued:** 7 December 2026
**Status:** **PROPOSED DETAILED TECHNICAL DESIGN — NOT AN APPROVED PHYSICAL SCHEMA**
**Scope:** Release 1: Admissions, Student Management, Student Fee Management and required shared foundations
**Technology baseline:** MariaDB 11.8 / Python FastAPI / Next.js
**Reference baseline:** `SCHOOL-ERP-CP004-LOGICAL-DATABASE-BLUEPRINT.md`; `ARCHITECTURE-DECISIONS.md` (Checkpoint 003, the original 21 approved Checkpoint 004 technical decisions, and 8 additional Checkpoint 004-F Product Owner decisions — without retroactively reclassifying the original 21 technical decisions as 29); `PRODUCT-SCOPE.md`; `AUTOMATION-PRINCIPLES.md`; `IMPLEMENTATION-ROADMAP.md`.
**Authority:** Product Owner approves business and architectural decisions. This document proposes implementation detail **for review**, not approval to implement.
**Safety boundary:** No SQL has been executed. This document authorizes **no** DDL, migrations, database updates, application code, deployments, repository/Git changes, live service integration or real-student data import.

---

## 1. Purpose, acceptance boundaries and how to read this document

This single specification brings together the *proposed* physical entity catalogue, field dictionary, relationship matrix, candidate indexes/constraints, domain state models, transaction and financial posting rules, data protection boundaries, failure cases, migration sequencing and unresolved approval gates. Its objective is to avoid a second document merely to explain how these pieces fit together.

The contents have three distinct statuses:

- **APPROVED INVARIANT:** A binding requirement already approved in Checkpoints 003/004. It cannot be reversed by selecting table names or libraries.
- **PROPOSED TECHNICAL DESIGN:** A coherent default for implementation planning. Table names, SQL types, FK/unique strategies, state names and indexes are **not** independently approved. Do not create migrations from them until the design gate is accepted.
- **OPEN / BLOCKED:** A consequential decision or statutory interpretation remains unresolved. Such a row is deliberately *not* a permission to guess. It blocks the specific dependent schema/behavior, not unrelated planning.

### 1.1 Non-negotiable approved invariants

1. One shared MariaDB database, strict organization/tenant isolation and school-scoped server authorization (004-A-01, 004-B-01).
2. Separate schools and campuses, with historical tenant-scoped many-to-many assignments (004-A-02).
3. One permanent student identity **per tenant**; separate application, school admission, register record and academic-year enrollment histories (004-A-03/04).
4. Separate transactional, school-scoped, non-reusing Admission, GR and Receipt Number registries (004-A-05). GR issuance/reuse on lawful readmission remains subject to authoritative rule verification.
5. Configurable roles and school-scoped membership, central authentication with privileged MFA, append-only sensitive audit (004-B-02/03/04).
6. An authoritative student-fee ledger; verified payments separate from allocations; original records preserved on corrections; effective-dated assessment rules (004-C-01/02/03/04).
7. Structured, versioned school policies, one shared approval service, durable MariaDB events/jobs processed by Python worker/scheduler and deterministic legally compliant precedence (004-D-01/02/03/04).
8. Versioned REST/OpenAPI, private file bytes outside MariaDB, ordered controlled migrations and incremental synthetic pilot acceptance (004-E-01/02/03/04).
9. Release 1 modules only: Admissions, Student Management, Student Fees. No general ledger, academic exam delivery or native apps.

### 1.1.1 Complete Checkpoint 004 decision crosswalk

The following **21 approvals** are inherited unchanged; this specification offers detailed implementation proposals, not replacement approvals.

| Decision | Approved subject | Primary specification section |
|---|---|---|
| 004-A-01 | Shared database and strict tenant isolation | 1, 4, 8 |
| 004-A-02 | Historical many-to-many school/campus | 3, 4, 6 |
| 004-A-03 | Permanent tenant-scoped student identity | 3, 4, 6 |
| 004-A-04 | Independent historical academic-year enrollments | 3, 4, 6 |
| 004-A-05 | Independent transactional number series | 3, 5, 6 |
| 004-B-01 | Server-enforced tenant/school permissions | 4, 8 |
| 004-B-02 | Configurable scoped roles/permissions | 3, 4, 8 |
| 004-B-03 | Central sessions, secure cookies and privileged MFA | 3, 8 |
| 004-B-04 | Append-only sensitive audit | 3, 8 |
| 004-C-01 | Authoritative immutable student-fee ledger | 3, 7 |
| 004-C-02 | Distinct verified payments and allocations | 3, 7 |
| 004-C-03 | Compensating adjustments, reversals, refunds | 3, 7 |
| 004-C-04 | Effective-dated historic fee assessments | 3, 7, 9 |
| 004-D-01 | Structured versioned policy templates | 3, 9 |
| 004-D-02 | Central approvals and Operations Inbox | 3, 9 |
| 004-D-03 | Durable MariaDB jobs plus Python worker/scheduler | 3, 9 |
| 004-D-04 | Legal guardrails and explicit policy precedence | 9, 12 |
| 004-E-01 | Versioned REST/OpenAPI contract | 8, 11, 13 |
| 004-E-02 | Private files outside MariaDB; scoped metadata | 3, 8 |
| 004-E-03 | Ordered migrations and recovery verification | 10 |
| 004-E-04 | Incremental synthetic pilot and owner gates | 10, 11 |

### 1.2 Proposed conventions, not product decisions

- Table names: singular `snake_case`; internal PK: `id BIGINT UNSIGNED` allocated by database **or** another approved stable surrogate strategy. This specification illustrates `BIGINT UNSIGNED`; do not confuse with school-visible business identifiers.
- Tenant key: `organization_id BIGINT UNSIGNED NOT NULL` on every tenant-owned table that can practicably carry it. Denormalization requires composite FK/transaction validation so child organization keys cannot disagree with their parent.
- School key: `school_id BIGINT UNSIGNED` on school-owned business records; may be nullable only when a genuinely tenant-wide record is supported. Never infer authorization from a nullable school key alone.
- Text: `utf8mb4`, explicit collation decisions (especially for GR/Admission/Receipt numbers). Numeric business identifiers are **VARCHAR**, preserving leading zeros and punctuation.
- Time: persist UTC instants in `DATETIME(6)` **with application-controlled UTC convention**; record school IANA timezone for local-date semantics. `DATE` is used for policy-relevant school calendar dates. The database `DATETIME` type has no built-in timezone: enforce conversions in services.
- Money: `DECIMAL(18,2)` for proposed INR ledger values; keep currency `CHAR(3)` and explicitly decide whether currencies other than INR are supported. Never use floating point for fee amounts.
- State: `VARCHAR(32)` backed by documented application transition validation (or stable lookup codes); avoid adding DB `ENUM` before migration strategy is agreed.
- Audit: immutable history is logical append-only plus DB/service privileges, monitoring, retention and recovery controls; `created_at` alone does not make a table immutable.
- All suggested indexes and constraints require MariaDB 11.8 capability and migration-tool verification. A text field marked `UNIQUE` below is a *candidate*, not a verified legal normalization rule.
- `required` below means required for a valid *persisted row at its stated lifecycle stage*, not necessarily required on the first user-facing form. Drafts and imports may need separate validation states.

### 1.3 Common column templates (expanded by reference in dictionaries)

| Template | Proposed fields | Applies to | Important notes |
|---|---|---|---|
| `TENANT` | `id BIGINT UNSIGNED PK`, `organization_id BIGINT UNSIGNED NOT NULL`, `created_at DATETIME(6) NOT NULL`, `created_by_user_id BIGINT UNSIGNED NULL` | Tenant-owned mutable records | `organization_id` must be validated structurally; creator can be service actor instead of a user. |
| `SCHOOL` | `TENANT` + `school_id BIGINT UNSIGNED NOT NULL` | School-owned records | Scope both school ID **and** tenant key. |
| `VERSIONED` | `version_no INT UNSIGNED`, `effective_from DATETIME(6)`, `effective_to DATETIME(6) NULL`, `status VARCHAR(32)` | Configured policies, numbering formats | No overlapping *published* intervals for the same applicability unless formally defined. |
| `AUDIT-CONTEXT` | `actor_type VARCHAR(16)`, `actor_id VARCHAR(100) NULL`, `correlation_id CHAR(36)`, `occurred_at DATETIME(6)` | Immutable events | Avoid raw personal data and secrets in before/after payloads. |
| `LIFECYCLE` | `status VARCHAR(32)`, `updated_at DATETIME(6)`, `row_version INT UNSIGNED` | Mutable stateful tables | Optimistic concurrency optional; don't use on append-only facts to overwrite history. |

Where a table below lists `TENANT` or `SCHOOL`, it incorporates the listed template fields. A global `user_account` and permission catalog are explicit exceptions and must never provide implicit access to any tenant.

---

## 2. Proposed domain architecture and entity register

The database is **one shared MariaDB schema**, separated into logical modules, not different physical databases. The following register is a *candidate table inventory*; an entity tagged `CANDIDATE` may be collapsed or split only with a documented equivalence and retention of its invariants. `BLOCKED` means its precise FK/cardinality or posting behavior cannot be frozen until a listed gate is resolved.

| Domain | Candidate entities | Coverage |
|---|---:|---|
| Institution & academic structure | 10 | organization, school, campus, school_campus_assignment, school_board_affiliation, academic_year, academic_level, class_unit, section_unit, academic_progression_rule |
| Identity, roles & security | 10 | user_account, organization_membership, user_invitation, permission, role, role_permission, role_assignment, auth_session, mfa_factor, security_event |
| Students, admissions & GR | 19 | student, guardian, student_guardian, admission_application, application_requirement, admission_exam, admission_review_case, admission_decision, school_admission, general_register_entry, admission_register_link, academic_enrollment, student_transfer, student_withdrawal, student_readmission, promotion_batch, promotion_item, numbering_scheme, numbering_allocation |
| Student fee obligations & money | 17 | fee_head, fee_structure, fee_structure_version, student_fee_assignment, fee_obligation, fee_ledger_entry, payment, payment_evidence, payment_allocation, receipt, concession_award, late_fee_assessment, financial_adjustment, refund, refund_disbursement, opening_balance_import, fee_balance_projection |
| Policies, approvals & automation | 13 | policy_definition, policy_version, policy_evaluation, approval_request, approval_step, approval_decision, domain_event, automation_job, job_attempt, notification_template, notification_delivery, scheduled_report, scheduled_report_recipient |
| Documents, audit & imports | 5 | document_record, document_link, audit_event, import_batch, import_row_result |

**Inventory count:** 74 proposed logical-to-physical table candidates. This is **not a mandate to create 74 tables immediately**. Design simplification must not break approved invariants.

### 2.1 Critical model split points

- `student` is independent of `admission_application`, `school_admission`, `general_register_entry` and `academic_enrollment`. An unconfirmed application can exist without a canonical student record.
- `general_register_entry` and `admission_register_link` deliberately separate a register's legally relevant record from an admission. This **does not** approve reusing a GR Number; the linkage/cardinality is blocked on legal verification.
- `payment` is a verified money collection, `payment_allocation` describes application to obligations, `receipt` is evidence of verified collection, and `fee_ledger_entry` represents the *sole authoritative economic effects*. **Do not post both payment and allocation as two deductions for the same rupees.**
- `user_account` may exist outside a tenant. Only `organization_membership` and scoped role assignments confer authorized institution access.
- Generic `subject_kind`/`subject_id` columns are proposed for heterogeneous workflows; **they are not real foreign keys**. The physical design must specify an allowlisted type registry and transactionally validate subject organization/school, or replace them with typed linkage tables.
- School configuration is not arbitrary SQL or code execution. Policies are versioned structured data interpreted by approved services.

---

## 3. Proposed entity dictionaries — field-level baseline

Each row below identifies a *candidate* table, common-field template, required relationship/data columns and invariants. Where data type is `VARBINARY(...)`, the precise length, envelope encryption and key management are **OPEN**, not executable SQL. Business JSON types are only for validated variable configuration/payloads; critical FK, amounts, workflow state and tenant scope stay relational.

### 3.1 Institution & academic structure

| Candidate table | Common fields | Additional proposed columns | Key checks / status |
|---|---|---|---|
| `organization` | `GLOBAL` | id BIGINT PK; legal_name VARCHAR(240); display_name VARCHAR(160); status VARCHAR(24); timezone VARCHAR(64) | **PROPOSED**. Immutable tenant identity; status lifecycle restricts onboarding; independent tenant permissions. |
| `school` | `TENANT` | school_code VARCHAR(40); legal/display name VARCHAR(200); status VARCHAR(24); primary_board_code VARCHAR(24) NULL | **PROPOSED**. Candidate UNIQUE(organization_id, school_code); stable school reference; board templates editable. |
| `campus` | `TENANT` | campus_code VARCHAR(40) NULL; name VARCHAR(180); address_json JSON NULL; status VARCHAR(24) | **PROPOSED**. One physical site can host several same-tenant schools; no implicit cross-tenant sharing. |
| `school_campus_assignment` | `SCHOOL` | campus_id FK; starts_on DATE; ends_on DATE NULL; status VARCHAR(24) | **PROPOSED**. School and campus same tenant; no overlapping identical active assignments; campus-at-enrollment is OPEN. |
| `school_board_affiliation` | `SCHOOL` | board_code VARCHAR(24); starts_on DATE; ends_on DATE NULL; evidence_document_id FK NULL | **PROPOSED**. Board code not automatic class mapping; historical affiliation preserved. |
| `academic_year` | `SCHOOL` | year_code VARCHAR(40); label VARCHAR(100); starts_on DATE; ends_on DATE; status VARCHAR(24) | **PROPOSED**. Candidate UNIQUE(org,school,year_code); `ends_on >= starts_on`; overlaps decision OPEN. |
| `academic_level` | `SCHOOL` | level_code VARCHAR(40); label VARCHAR(120); sort_order INT; parent_level_id FK NULL; valid_from DATE; valid_to DATE NULL | **PROPOSED**. No universal class range; cyclic parent relationships prohibited; historical snapshots. |
| `class_unit` | `SCHOOL` | class_code VARCHAR(40); label VARCHAR(120); academic_level_id FK NULL; sort_order INT; valid_from DATE; valid_to DATE NULL | **PROPOSED**. Class belongs to same school as level; avoid hardcoded board-specific names. |
| `section_unit` | `SCHOOL` | class_id FK; section_code VARCHAR(40); label VARCHAR(120); valid_from DATE; valid_to DATE NULL | **PROPOSED**. Same-tenant/school class; duplicate active labels prevented within configured scope. |
| `academic_progression_rule` | `SCHOOL` | source_class_id FK; target_class_id FK; policy_version_id FK; priority INT; status VARCHAR(24) | **PROPOSED**. Allows repeat/skip/section exceptions; validated before promotion batch. |

### 3.2 Identity, roles & security

| Candidate table | Common fields | Additional proposed columns | Key checks / status |
|---|---|---|---|
| `user_account` | `GLOBAL` | id BIGINT PK; login_email VARCHAR(254) NULL; email_verified_at DATETIME NULL; account_status VARCHAR(24); credential_ref VARCHAR(200) NULL | **PROPOSED**. Verified login identity unique under chosen normalization; provider and credentials design OPEN. |
| `organization_membership` | `TENANT` | user_id FK; membership_status VARCHAR(24); joined_at DATETIME NULL; revoked_at DATETIME NULL | **PROPOSED**. Membership independent of role/school assignment; prevent duplicate active membership. |
| `user_invitation` | `TENANT` | invited_contact VARCHAR(254); invited_by FK; proposed_role_id FK; proposed_school_id FK NULL; token_hash VARBINARY(64); expires_at DATETIME; status VARCHAR(24) | **PROPOSED**. Hash token, expire and single-use; role/school validated again on acceptance. |
| `permission` | `GLOBAL` | code VARCHAR(120); resource VARCHAR(80); action VARCHAR(60); description VARCHAR(240) | **PROPOSED**. Candidate UNIQUE(code); permissions added through product releases; not customer-created executable capabilities. |
| `role` | `TENANT` | role_code VARCHAR(64); display_name VARCHAR(120); is_system_role BOOL; status VARCHAR(24); template_code VARCHAR(64) NULL | **PROPOSED**. Tenant-scoped; permissions come from `role_permission` only (no `is_super_admin` bypass); tenant roles not editable by school admins. |
| `role_permission` | `TENANT` | role_id FK; permission_id FK; grant_status VARCHAR(24) | **PROPOSED**. Candidate UNIQUE(org,role,permission); changes audited and version/effective semantics designed. |
| `role_assignment` | `TENANT` | membership_id FK; role_id FK; scope_type VARCHAR(16); school_id FK NULL; starts_at DATETIME; ends_at DATETIME NULL; status VARCHAR(24) | **PROPOSED**. `CHECK ((scope_type='TENANT' AND school_id IS NULL) OR (scope_type='SCHOOL' AND school_id IS NOT NULL))`; NULL `school_id` alone never grants access. |
| `auth_session` | `GLOBAL` | user_id FK; session_token_hash VARBINARY(64); issued_at DATETIME; expires_at DATETIME; revoked_at DATETIME NULL; mfa_level VARCHAR(24) | **PROPOSED**. Secure HttpOnly cookie; CSRF strategy and privilege-change revocation OPEN. |
| `mfa_factor` | `GLOBAL` | user_id FK; method VARCHAR(32); secret_ciphertext VARBINARY(...) NULL; enabled_at DATETIME; last_verified_at DATETIME NULL | **PROPOSED**. Factor secrets protected; physical encryption format and recovery flow OPEN. |
| `security_event` | `TENANT` | user_id FK NULL; event_type VARCHAR(80); school_id FK NULL; occurred_at DATETIME; redacted_context JSON | **PROPOSED**. Tenant-scoped security events; platform-level security events live in separate `platform_security_event` (Option A). |

**Implementation note, 2026-12-07 (Foundation 2B, migration 0003).** Built: `user_account`, `organization_membership`, `permission`, `role`, `role_permission`, `role_assignment`, plus `platform_operator`, `platform_role_assignment`, `platform_bootstrap`, `support_access_grant` and `support_access_grant_action`. Differences from the table above, as engineering choices rather than new product decisions: `credential_ref` is deferred to M1B; `login_email` is unique only once verified (final normalization stays open, G09); membership `REVOKED` is final and reinstatement adds a row; tenant access tables record `created_by_user_id`. `user_invitation`, `auth_session`, `mfa_factor` and `security_event` are not built. The migration is the authority for exact columns and constraints.

### 3.3 Students, admissions & GR

| Candidate table | Common fields | Additional proposed columns | Key checks / status |
|---|---|---|---|
| `student` | `TENANT` | legal_name VARCHAR(200); preferred_name VARCHAR(200) NULL; birth_date DATE NULL; status VARCHAR(24); identity_review_status VARCHAR(24) | **PROPOSED**. Never use GR/admission display number as PK; privacy classification; no auto fuzzy merge. |
| `guardian` | `TENANT` | name VARCHAR(200); phone_ciphertext VARBINARY(...) NULL; email VARCHAR(254) NULL; contact_status VARCHAR(24) | **PROPOSED**. Multiple guardians/students; encrypted or access-restricted contacts by design. |
| `student_guardian` | `TENANT` | student_id FK; guardian_id FK; relation_code VARCHAR(40); can_receive_notice BOOL; starts_on DATE; ends_on DATE NULL | **PROPOSED**. Verify tenant equality; changing custody/contact rights effective-dated and auditable. |
| `admission_application` | `SCHOOL` | candidate_reference VARCHAR(64); student_id FK NULL; academic_year_id FK; target_class_id FK; workflow_status VARCHAR(32); policy_version_id FK NULL | **PROPOSED**. Must exist without student; preliminary identity matching not final confirmation; preserve applicant details. |
| `application_requirement` | `SCHOOL` | application_id FK; requirement_code VARCHAR(80); status VARCHAR(32); verified_by FK NULL; document_id FK NULL | **PROPOSED**. Versioned requirement basis; files require authorized links. |
| `admission_exam` | `SCHOOL` | application_id FK; required BOOL; scheduled_at DATETIME NULL; conducted_at DATETIME NULL; maximum_marks DECIMAL(10,2) NULL; obtained_marks DECIMAL(10,2) NULL; pass_flag BOOL NULL; evaluated_policy_version_id FK NULL | **PROPOSED**. Calculated result deterministic; editable text bands; failed result retained if override. |
| `admission_review_case` | `SCHOOL` | application_id FK; matched_student_id FK NULL; case_status VARCHAR(24); reviewer_id FK NULL; rationale TEXT NULL | **PROPOSED**. No automatic merge on similar names; final confirmation blocked during unresolved case. |
| `admission_decision` | `SCHOOL` | application_id FK; approval_request_id FK NULL; decision_code VARCHAR(32); reason TEXT NULL; decided_at DATETIME | **PROPOSED**. Optional separate from central approvals; preserve failed exam result and override reason. |
| `school_admission` | `SCHOOL` | student_id FK; application_id FK NULL; admission_number_allocation_id FK; admitted_on DATE; status VARCHAR(24); finalization_key VARCHAR(120) | **PROPOSED**. Identity resolved first; school number allocated once; multiple historical admissions allowed. |
| `general_register_entry` | `SCHOOL` | gr_number VARCHAR(100); entry_date DATE; source_type VARCHAR(24); first_admission_id FK NULL; status VARCHAR(24) | **BLOCKED-GR**. Legally compliant GR semantics OPEN; number reuse forbidden for another student; imported text retained. |
| `admission_register_link` | `SCHOOL` | school_admission_id FK; register_entry_id FK; link_type VARCHAR(32); linked_at DATETIME | **BLOCKED-GR**. Makes lawful historical reuse possible without assuming 1:1 cardinality; require student/school consistency. |
| `academic_enrollment` | `SCHOOL` | student_id FK; school_admission_id FK; academic_year_id FK; class_id FK; section_id FK NULL; starts_on DATE; ends_on DATE NULL; status VARCHAR(24) | **PROPOSED**. No overwrite on promotion; valid overlap and dual-enrollment exceptions OPEN. |
| `student_transfer` | `TENANT` | student_id FK; source_school_id FK; destination_school_id FK; source_admission_id FK; destination_admission_id FK NULL; effective_on DATE; approval_request_id FK NULL; status VARCHAR(24) | **PROPOSED**. Preserve original GR and school fee liabilities; no cross-tenant transfer using same ID. |
| `student_withdrawal` | `SCHOOL` | school_admission_id FK; reason_code VARCHAR(80); effective_on DATE; clearance_status VARCHAR(24); approval_request_id FK NULL; issued_document_id FK NULL | **PROPOSED**. Preserve enrollment/register/fees; clearance exceptions permitted only within law. |
| `student_readmission` | `SCHOOL` | student_id FK; previous_admission_id FK; new_admission_id FK NULL; requested_on DATE; approval_request_id FK NULL | **BLOCKED-GR**. Same canonical identity; GR issuance/relink OPEN until rules verified. |
| `promotion_batch` | `SCHOOL` | source_year_id FK; target_year_id FK; status VARCHAR(24); approval_request_id FK NULL; requested_by FK | **PROPOSED**. Batch status and per-item outcomes; previews do not mutate enrollments. |
| `promotion_item` | `SCHOOL` | promotion_batch_id FK; source_enrollment_id FK; target_class_id FK; target_section_id FK NULL; exception_reason TEXT NULL; target_enrollment_id FK NULL; status VARCHAR(24) | **PROPOSED**. Retries cannot create duplicate next-year enrollment; allowed repeats/skips preserved. |
| `numbering_scheme` | `SCHOOL` | number_type VARCHAR(24); format_version INT; prefix VARCHAR(40); suffix VARCHAR(40); digit_width SMALLINT; next_value BIGINT; reset_policy VARCHAR(40); active_from DATE | **PROPOSED**. Separate ADMISSION, GR, RECEIPT; effective dating; protected lock/update and non-reuse. |
| `numbering_allocation` | `SCHOOL` | scheme_id FK; sequence_value BIGINT; rendered_number VARCHAR(120); owner_kind VARCHAR(40); owner_id BIGINT NULL; idempotency_key VARCHAR(120); issuance_status VARCHAR(24) | **PROPOSED**. Unique school+type+rendered text across all scheme versions; never assign issued number twice. |

### 3.4 Student fee obligations & money

| Candidate table | Common fields | Additional proposed columns | Key checks / status |
|---|---|---|---|
| `fee_head` | `SCHOOL` | head_code VARCHAR(50); name VARCHAR(120); active BOOL; historical_label_snapshot VARCHAR(120) NULL | **PROPOSED**. Historical obligations/receipts retain original label; no destructive rename effects. |
| `fee_structure` | `SCHOOL` | academic_year_id FK; structure_code VARCHAR(50); description VARCHAR(240); status VARCHAR(24) | **PROPOSED**. School-scoped and configurable by class/category; one published version rule. |
| `fee_structure_version` | `SCHOOL` | fee_structure_id FK; version_no INT; effective_from DATETIME; effective_to DATETIME NULL; definition_json JSON; policy_version_id FK NULL | **PROPOSED**. Published version immutable; assessed obligations pin applied version. |
| `student_fee_assignment` | `SCHOOL` | student_id FK; school_admission_id FK; academic_enrollment_id FK NULL; structure_version_id FK; assigned_on DATE; status VARCHAR(24) | **PROPOSED**. Avoid double assignment from repeated confirmations; derived charges recorded separately. |
| `fee_obligation` | `SCHOOL` | student_id FK; school_admission_id FK; academic_year_id FK; fee_head_id FK; fee_structure_version_id FK NULL; due_on DATE; original_amount DECIMAL(18,2); currency CHAR(3); status VARCHAR(24) | **PROPOSED**. Immutable assessed basis after posting; adjustment through separate records; admission/year vs enrollment association decided. |
| `fee_ledger_entry` | `SCHOOL` | student_id FK; obligation_id FK NULL; entry_kind VARCHAR(40); amount_signed DECIMAL(18,2); currency CHAR(3); source_kind VARCHAR(40); source_id BIGINT; posted_at DATETIME; reversal_of_entry_id FK NULL | **BLOCKED-FIN**. Exactly one economic effect per source posting; sign matrix and meaning OPEN before implementation. |
| `payment` | `SCHOOL` | student_id FK; payer_guardian_id FK NULL; payment_channel VARCHAR(24); amount DECIMAL(18,2); currency CHAR(3); verification_status VARCHAR(24); confirmed_at DATETIME NULL; external_reference VARCHAR(160) NULL | **PROPOSED**. Unverified funds cannot be allocated/receipted; provider idempotency and reconciliation. |
| `payment_evidence` | `SCHOOL` | payment_id FK; evidence_kind VARCHAR(40); provider_ref VARCHAR(160) NULL; verifier_id FK NULL; evidence_document_id FK NULL; verified_at DATETIME NULL | **PROPOSED**. Screenshot alone never sufficient; avoid secrets; reconciliation and check status logged. |
| `payment_allocation` | `SCHOOL` | payment_id FK; fee_obligation_id FK; amount DECIMAL(18,2); applied_at DATETIME; allocation_intent_key VARCHAR(120); status VARCHAR(24) | **BLOCKED-FIN**. Must not exceed confirmed available funds or outstanding obligation; exact posting representation OPEN. |
| `receipt` | `SCHOOL` | payment_id FK; numbering_allocation_id FK; issued_on DATETIME; document_id FK NULL; status VARCHAR(24) | **PROPOSED**. Issued number remains reserved even when voided; no receipt for unverified money. |
| `concession_award` | `SCHOOL` | student_id FK; obligation_id FK NULL; policy_version_id FK NULL; requested_amount DECIMAL(18,2); approved_amount DECIMAL(18,2) NULL; approval_request_id FK NULL; status VARCHAR(24) | **PROPOSED**. Role amount/percentage limits; partial payments are NOT discounts. |
| `late_fee_assessment` | `SCHOOL` | fee_obligation_id FK; policy_version_id FK; assessment_period_key VARCHAR(80); amount DECIMAL(18,2); assessed_at DATETIME; status VARCHAR(24) | **PROPOSED**. Unique charge per obligation/policy/window; caps and grace; legally permissible penalties verified. |
| `financial_adjustment` | `SCHOOL` | student_id FK; target_source_kind VARCHAR(40); target_source_id BIGINT; reason_code VARCHAR(40); amount DECIMAL(18,2); approval_request_id FK NULL; status VARCHAR(24) | **BLOCKED-FIN**. Must have validated source/tenant association and compensating ledger effect; no destructive edits. |
| `refund` | `SCHOOL` | payment_id FK NULL; student_id FK; reason_code VARCHAR(40); requested_amount DECIMAL(18,2); approved_amount DECIMAL(18,2) NULL; verified_disbursed_at DATETIME NULL; status VARCHAR(24) | **BLOCKED-FIN**. COMPLETE only after verified payout; cause-based ledger consequence OPEN. |
| `refund_disbursement` | `SCHOOL` | refund_id FK; disbursement_key VARCHAR(120); amount DECIMAL(18,2); provider_reference VARCHAR(160) NULL; verification_state VARCHAR(24) | **BLOCKED-FIN**. Idempotent external payout; no double payout; reconcile before completion. |
| `opening_balance_import` | `SCHOOL` | student_id FK; import_batch_id FK; cutoff_on DATE; amount DECIMAL(18,2); currency CHAR(3); posting_source_key VARCHAR(120) | **PROPOSED**. Exactly one ledger opening entry per approved import row; never invent legacy detail. |
| `fee_balance_projection` | `SCHOOL` | student_id FK; as_of_posting_id BIGINT; outstanding DECIMAL(18,2); unapplied_funds DECIMAL(18,2); reconciled_at DATETIME | **PROPOSED**. Not source of truth; rebuilt/reconciled against authoritative ledger. |

### 3.5 Policies, approvals & automation

| Candidate table | Common fields | Additional proposed columns | Key checks / status |
|---|---|---|---|
| `policy_definition` | `GLOBAL` | policy_code VARCHAR(80); schema_version INT; domain VARCHAR(32); definition_schema_json JSON; regulatory_guardrail_code VARCHAR(80) NULL | **PROPOSED**. Products define templates; no arbitrary user-supplied executable code. |
| `policy_version` | `TENANT` | policy_definition_id FK; school_id FK NULL; academic_year_id FK NULL; version_no INT; effective_from DATETIME; effective_to DATETIME NULL; settings_json JSON; status VARCHAR(24) | **PROPOSED**. Validate types; enforce published overlap/precedence constraints; retain exact applied version. |
| `policy_evaluation` | `TENANT` | school_id FK NULL; policy_version_id FK; subject_kind VARCHAR(40); subject_id BIGINT; evaluation_result VARCHAR(40); input_digest CHAR(64); occurred_at DATETIME | **PROPOSED**. Do not expose sensitive data in evaluation logs; same-tenant linked subject checks. |
| `approval_request` | `TENANT` | school_id FK NULL; request_kind VARCHAR(50); subject_kind VARCHAR(50); subject_id BIGINT; requester_membership_id FK; reason TEXT; policy_version_id FK NULL; status VARCHAR(24); expires_at DATETIME NULL | **PROPOSED**. One authoritative inbox item; polymorphic subject security demands explicit resolver. |
| `approval_step` | `TENANT` | approval_request_id FK; sequence_no INT; required_permission VARCHAR(100); status VARCHAR(24); escalated_at DATETIME NULL | **PROPOSED**. No unauthorized self-approval; deterministically handle concurrent changes. |
| `approval_decision` | `TENANT` | approval_request_id FK; approval_step_id FK; actor_membership_id FK; decision_code VARCHAR(24); remark TEXT NULL; decided_at DATETIME | **PROPOSED**. Required remarks enforced; each approval step transitions once; preserve all outcomes. |
| `domain_event` | `TENANT` | school_id FK NULL; aggregate_kind VARCHAR(50); aggregate_id BIGINT; event_type VARCHAR(80); source_event_key VARCHAR(120); payload_json JSON NULL; occurred_at DATETIME | **PROPOSED**. Persist with business transaction where possible; minimized PII; unique event identity. |
| `automation_job` | `TENANT` | school_id FK NULL; domain_event_id FK NULL; job_kind VARCHAR(80); scheduled_for DATETIME; state VARCHAR(24); attempts INT; lease_until DATETIME NULL; idempotency_key VARCHAR(120) | **PROPOSED**. Race-safe claim, bounded retries, tenant scope validation, visibility on poison jobs. |
| `job_attempt` | `TENANT` | job_id FK; attempt_no INT; started_at DATETIME; completed_at DATETIME NULL; result_code VARCHAR(40); error_redacted TEXT NULL | **PROPOSED**. Append-only attempts, correlated; no student personal data in debug logs. |
| `notification_template` | `TENANT` | school_id FK NULL; language_code VARCHAR(10); channel VARCHAR(24); template_key VARCHAR(80); version_no INT; body_template TEXT; status VARCHAR(24) | **PROPOSED**. English/Gujarati/Hindi Unicode; effective policy/consent and rate controls. |
| `notification_delivery` | `TENANT` | school_id FK NULL; job_id FK; template_id FK; recipient_ref VARCHAR(120); provider_message_id VARCHAR(160) NULL; delivery_state VARCHAR(24); suppressed_reason VARCHAR(80) NULL | **PROPOSED**. Re-check latest balances, recipient rights/consent and deduplicate; provider delivery not exactly once. |
| `scheduled_report` | `TENANT` | school_id FK NULL; owner_membership_id FK; report_code VARCHAR(80); schedule_expression VARCHAR(160); status VARCHAR(24); last_run_at DATETIME NULL | **PROPOSED**. Validate owner and recipient rights at send and access; scope report rows to allowed schools. |
| `scheduled_report_recipient` | `TENANT` | scheduled_report_id FK; membership_id FK; delivery_channel VARCHAR(24); status VARCHAR(24) | **PROPOSED**. Cannot use a stale grant to distribute another school data. |

### 3.6 Documents, audit & imports

| Candidate table | Common fields | Additional proposed columns | Key checks / status |
|---|---|---|---|
| `document_record` | `TENANT` | storage_provider_key VARCHAR(80); object_key VARCHAR(512); sha256 CHAR(64); mime_type VARCHAR(160); size_bytes BIGINT; purpose VARCHAR(80); retention_code VARCHAR(80) | **PROPOSED**. Private storage; backend authorization at every access; issued receipts/LC immutable provenance. |
| `document_link` | `TENANT` | document_id FK; school_id FK NULL; subject_kind VARCHAR(50); subject_id BIGINT; relationship_code VARCHAR(80) | **PROPOSED**. Polymorphic subject resolver verifies scope; generic links alone cannot enforce FK. |
| `audit_event` | `TENANT` | school_id FK NULL; actor_kind VARCHAR(24); actor_id VARCHAR(100); action_code VARCHAR(100); subject_kind VARCHAR(50); subject_id BIGINT; policy_version_id FK NULL; changed_fields_redacted JSON; occurred_at DATETIME | **PROPOSED**. Tenant-scoped append-only (`INSERT`/`SELECT` only for `app` DB role); platform events stored separately in `platform_audit_event` (Option A). |
| `import_batch` | `TENANT` | school_id FK NULL; import_kind VARCHAR(40); source_sha256 CHAR(64); mapping_version INT; requested_by FK; approved_by FK NULL; batch_status VARCHAR(24) | **PROPOSED**. Preview validation; approvals; no duplicate committed batch effects. |
| `import_row_result` | `TENANT` | import_batch_id FK; source_row_no INT; status VARCHAR(24); target_kind VARCHAR(50) NULL; target_id BIGINT NULL; error_codes_json JSON NULL | **PROPOSED**. Unique batch+row; minimal sensitive duplication; retry-safe migrations. |

### 3.7 Column, retention and naming decisions still to finalize

1. UUID versus `BIGINT` surrogate identity, `AUTO_INCREMENT` allocation behavior in multi-instance services, and identifier exposure in API URLs.
2. SQL VARCHAR collation and Unicode normalization for legally significant GR numbers; preserve original entered/imported spelling and leading zeros while defining an independent safe comparison rule, if permitted.
3. Exact `JSON` use and validation (MariaDB treats `JSON` as a compatibility alias with relevant constraints; verify actual 11.8 behavior). No personal/financial foreign keys hidden in JSON.
4. `created_by_user_id` on automated actions must allow a service actor and contain tenant-safe linkage. Prefer `actor_type` plus actor reference where necessary.
5. Currency support and scale, signed amounts, maximum amounts and negative-value restrictions. `DECIMAL(18,2)` is a proposal appropriate for INR amounts, not an approved universal monetary representation.
6. Nullable status/time columns reflect valid lifecycle stage. Published/confirmed rows impose stricter checks than drafts; do not force incomplete applications to carry confirmed-only columns.
7. Record retention, pseudonymization, deletion and audit redaction must be reconciled with applicable Indian student-data rules; immutable *economic effect* does not automatically justify eternal retention of all personally identifying details.
8. Versioned names/labels should snapshot the values printed on original receipts, certificates and fee assessments; a later rename cannot rewrite issued evidence.

---

## 4. Relationship matrix — multiplicity, tenant boundary and delete behavior

**Notation:** `1:N` means one parent to many children; `M:N` is represented by an explicit assignment table. All links marked `SAME-TENANT` require structural FK/transaction validation, *not* only a frontend restriction. `RESTRICT` means no physical cascade across historical business data; retention/anonymization exceptions require approved handling.

| Parent | Child FK / association | Cardinality | Scope enforcement | Delete / historical rule | Gate |
|---|---|---|---|---|
| organization | school.organization_id | 1:N | tenant key | RESTRICT | — |
| organization | campus.organization_id | 1:N | tenant key | RESTRICT | — |
| school + campus | school_campus_assignment.school_id/campus_id | M:N | SAME-TENANT composite | preserve dated links | campus overlap policy |
| school | school_board_affiliation.school_id | 1:N | SAME-TENANT | preserve | — |
| school | academic_year.school_id | 1:N | SAME-TENANT | RESTRICT | year overlaps |
| school | academic_level.school_id | 1:N | SAME-TENANT | RESTRICT | — |
| academic_level | class_unit.academic_level_id | 0..1:N | SAME-SCHOOL | RESTRICT | — |
| class_unit | section_unit.class_id | 1:N | SAME-SCHOOL | RESTRICT | — |
| class_unit | academic_progression_rule.source/target | 1:N | SAME-SCHOOL | retain versions | — |
| user_account | organization_membership.user_id | 1:N | auth membership | revoke not delete | — |
| organization | organization_membership.organization_id | 1:N | tenant | RESTRICT | — |
| organization_membership | role_assignment.membership_id | 1:N | SAME-TENANT | end date | — |
| role | role_permission.role_id | 1:N | SAME-TENANT | audit changes | — |
| permission | role_permission.permission_id | 1:N | global catalog | RESTRICT | — |
| role | role_assignment.role_id | 1:N | SAME-TENANT | end date | — |
| school | role_assignment.school_id | 0..1:N | SAME-TENANT | revoke scope | tenant-wide rules |
| user_account | auth_session.user_id | 1:N | session account | expire/revoke | auth design |
| student | student_guardian.student_id | 1:N | SAME-TENANT | preserve dated rights | — |
| guardian | student_guardian.guardian_id | 1:N | SAME-TENANT | preserve dated rights | — |
| school | admission_application.school_id | 1:N | SAME-TENANT | retain | — |
| student | admission_application.student_id | 0..1:N | SAME-TENANT | nullable before confirmation | duplicate handling |
| admission_application | admission_exam.application_id | 1:0..N | SAME-SCHOOL | retain exams | multiple exams policy |
| admission_application | admission_review_case.application_id | 1:0..N | SAME-SCHOOL | retain decisions | — |
| student | school_admission.student_id | 1:N | SAME-TENANT | RESTRICT | — |
| admission_application | school_admission.application_id | 0..1:0..1 | SAME-SCHOOL | no destructive delete | reapplication exceptions |
| school_admission | admission_register_link.school_admission_id | 1:N candidate | SAME-SCHOOL | RESTRICT | BLOCKED-GR |
| general_register_entry | admission_register_link.register_entry_id | 1:N candidate | SAME-SCHOOL/STUDENT | RESTRICT | BLOCKED-GR |
| school_admission | academic_enrollment.school_admission_id | 1:N | SAME-SCHOOL/STUDENT | preserve | overlap policy |
| academic_year | academic_enrollment.academic_year_id | 1:N | SAME-SCHOOL | preserve | — |
| class_unit | academic_enrollment.class_id | 1:N | SAME-SCHOOL | preserve | — |
| section_unit | academic_enrollment.section_id | 0..1:N | SAME-CLASS/SCHOOL | preserve | — |
| student | student_transfer.student_id | 1:N | SAME-TENANT | preserve transfers | — |
| school_admission | student_withdrawal.school_admission_id | 1:N candidate | SAME-SCHOOL | retain | multiple exit events |
| student | student_readmission.student_id | 1:N | SAME-TENANT | retain | BLOCKED-GR |
| school | numbering_scheme.school_id | 1:N | SAME-TENANT | never delete issued schemes | — |
| numbering_scheme | numbering_allocation.scheme_id | 1:N | SAME-SCHOOL | never reissue | — |
| school_admission | student_fee_assignment.school_admission_id | 1:N | SAME-SCHOOL/STUDENT | preserve | — |
| fee_structure | fee_structure_version.fee_structure_id | 1:N | SAME-SCHOOL | published immutable | — |
| student_fee_assignment | fee_obligation via source link | 1:N candidate | SAME-SCHOOL/STUDENT | posted amount immutable | source definition |
| fee_obligation | fee_ledger_entry.obligation_id | 1:N | SAME-SCHOOL/STUDENT | append-only | BLOCKED-FIN |
| payment | payment_allocation.payment_id | 1:N | SAME-SCHOOL/STUDENT | compensating correction | BLOCKED-FIN |
| fee_obligation | payment_allocation.fee_obligation_id | 1:N | SAME-SCHOOL/STUDENT | preserve | BLOCKED-FIN |
| payment | receipt.payment_id | 1:0..N candidate | SAME-SCHOOL | issued immutable | receipt grouping |
| payment | refund.payment_id | 0..1:N | SAME-SCHOOL/STUDENT | preserve | BLOCKED-FIN |
| refund | refund_disbursement.refund_id | 1:N | SAME-SCHOOL | retain attempts | BLOCKED-FIN |
| policy_definition | policy_version.policy_definition_id | 1:N | known catalogue | published immutable | precedence |
| policy_version | policy_evaluation.policy_version_id | 1:N | SAME-TENANT | append-only | — |
| approval_request | approval_step.approval_request_id | 1:N | SAME-TENANT | preserve | — |
| approval_step | approval_decision.approval_step_id | 1:N | SAME-TENANT | append-only | concurrency |
| domain_event | automation_job.domain_event_id | 1:0..N | SAME-TENANT | durable | — |
| automation_job | job_attempt.job_id | 1:N | SAME-TENANT | append-only | — |
| notification_template | notification_delivery.template_id | 1:N | SAME-TENANT | snapshot text/version | — |
| scheduled_report | scheduled_report_recipient.scheduled_report_id | 1:N | SAME-TENANT | revalidate recipient | — |
| document_record | document_link.document_id | 1:N | SAME-TENANT | retention-aware | polymorphic links |
| import_batch | import_row_result.import_batch_id | 1:N | SAME-TENANT | retain provenance | — |

### 4.1 Required tenant-safe foreign-key pattern (proposal)

For a tenant-owned parent `school (id, organization_id)`, consider a unique candidate key `(organization_id, id)` and a child FK from `(organization_id, school_id)` to that key. Apply the same idea to student, admission, academic year, payment/obligation and other cross-tenant sensitive references. MariaDB FK and index syntax/engine support must be tested using **non-production scratch design validation only after separately authorized execution**.

**Important:** Tenant equality is necessary but not sufficient for school equality. For example, a school-A fee obligation may not be allocated a school-B payment merely because both schools share the same tenant. Implement candidate `(organization_id, school_id, id)` parent keys (or equivalent validated transactional constraints) for school-scoped relationships. Include class/section compatibility checks that cannot be represented as simple FK equality where additional columns are required.

**Never** rely on a globally unique `id` alone as justification for accepting client-supplied identifiers without tenant/school scoped authorization. An untrusted `organization_id` in a URL or JSON payload does not grant access.

### 4.2 Temporal relationships and nullable scope

- Dated assignments/policies use explicit `valid_from` and an **exclusive** proposed `valid_to` convention for temporal comparison. This is a proposal; choose one convention across all domains before physical migration.
- Null school scope is allowed on some tenant-wide roles/policies/audits; authorize tenant-wide scope by permission plus membership rather than interpreting `NULL` as universal access.
- A platform-wide event is not automatically a tenant-owned event. Separate platform audit/telemetry from tenant audit visibility.
- Preserve historical academic and enrollment associations even if a school renames its classes or a campus closes.
- Polymorphic `subject_kind`/`subject_id` uses an allowlisted target registry and explicit foreign-entity scope validation **on every create/read/action**; prefer typed association rows for sensitive links if FK enforcement is not otherwise demonstrable.

---

## 5. Candidate uniqueness constraints and indexes

These are design candidates; final DDL requires SQL collation, prefix lengths, JSON validity, generated columns and MariaDB syntax testing.

| Table | Candidate uniqueness / index | Reason | Limitation or open item |
|---|---|---|---|
| `school` | `UNIQUE(organization_id, school_code)` | No duplicate school code per tenant | Codes may be nullable before activation. |
| `campus` | `UNIQUE(organization_id, campus_code)` if code required | Campus lookup | Nullable codes and renamed sites. |
| `school_campus_assignment` | Index `(organization_id, school_id, campus_id, starts_on)` | Timeline lookup | No-overlap interval rule requires transactional check/locking. |
| `academic_year` | `UNIQUE(organization_id, school_id, year_code)` | Period identity | Calendar overlap needs separate validation. |
| `class_unit`, `section_unit` | Scoping indexes including school and parent code | Configurable hierarchy | Temporal label reuse and renamed codes. |
| `organization_membership` | Active membership constraint user+tenant | Avoid duplicate grants | Filtered uniques not directly assumed; use model supporting historical rows. |
| `role_permission` | `UNIQUE(organization_id, role_id, permission_id)` | Avoid duplicate grants | Role-permission versioning may change key. |
| `role_assignment` | User/role/scope/starts index | Scope lookup | Temporal duplicate-active check needs careful design. |
| `user_invitation` | Unique active token hash; expiry index | Secure acceptance | Re-invites legitimate after expiration. |
| `auth_session` | Unique token digest; expiry/revocation index | Session invalidation | Token hashes not plain cookies. |
| `admission_application` | Candidate `(org,school,candidate_reference)` | School enquiry/app identity | Application lifecycle/reapplication may create multiple refs. |
| `school_admission` | `UNIQUE(organization_id, school_id, admission_number_allocation_id)` | One admission number allocation | Also unique rendered business number across all versions. |
| `general_register_entry` | Candidate `(org,school,gr_number_comparison_key)` | Non-reuse for different student | Canonical comparison must preserve legally significant original. **BLOCKED-GR**. |
| `admission_register_link` | Unique intended admission/register association | Register history | Legally valid cardinality **BLOCKED-GR**. |
| `academic_enrollment` | Index `(org,school,student,academic_year,status)` | Prevent accidental duplicate placement | Legitimate overlaps/dual enrollment are OPEN. |
| `numbering_scheme` | Active school+number-type+scheme/version index | Allocate correctly | Year reset and overlapping published schemes OPEN. |
| `numbering_allocation` | `UNIQUE(org,school,number_type,rendered_number)` via denormalization or registry | Never reuse displayed number | Need stable normalization/format; also unique idempotency. |
| `fee_structure_version` | `UNIQUE(org,school,structure_id,version_no)` | Immutable published version | Effective-interval overlap separately checked. |
| `student_fee_assignment` | Unique assignment-source intent key | Idempotency | Scholarship/plan replacement semantics OPEN. |
| `fee_obligation` | Unique charge-intent key per school/year/head/installment | Prevent double assessment | Multiple legitimate charges may share head/date. |
| `fee_ledger_entry` | `UNIQUE(org,school,source_kind,source_id,entry_kind,posting_version)` candidate | Exactly one posting per economic effect | Posting model **BLOCKED-FIN**; reversals are new sources. |
| `payment` | Tenant+provider+provider-payment-ID unique *when applicable* | Webhook replay protection | Cash/cheque reference semantics differ by channel. |
| `payment_allocation` | `UNIQUE(org,school,allocation_intent_key)` | Safe retries | Aggregate amount ceilings need DB transaction, not index alone. |
| `receipt` | `UNIQUE(org,school,numbering_allocation_id)` | One allocated number per issued artifact | Receipt-per-payment/grouping OPEN. |
| `late_fee_assessment` | Unique `(org,school,obligation,policy_version,assessment_period_key)` | No duplicate nightly penalty | Definition of assessment window OPEN. |
| `opening_balance_import` | Unique approved batch-row/source key | Idempotent historical opening | Re-import corrections separate adjustments. |
| `approval_decision` | Unique processed step transition intent | Prevent double application | Append-only decisions vs concurrency handled by request state. |
| `domain_event` | Unique `(org,event_type,source_event_key)` | Transactional outbox dedupe | Domain key semantics standardized by service. |
| `automation_job` | Unique `(org,job_kind,idempotency_key)` | Retry-safe job effects | Scheduled repeats require distinct occurrence keys. |
| `job_attempt` | Unique `(org,job_id,attempt_no)` | Monotonic attempt history | Leasing required for concurrent workers. |
| `notification_delivery` | Unique dispatch intent/channel/recipient/template occurrence key | Suppress duplicate sends | External provider exactly-once delivery not promised. |
| `import_row_result` | `UNIQUE(org,import_batch_id,source_row_no)` | Reproducible import result | Source row numbering preserved. |

**Index performance candidates:** `(organization_id,school_id,created_at)`, student name/search index subject to Unicode/privacy needs, fee obligations `(org,school,student,due_on,status)`, ledger `(org,school,student,posted_at,id)`, approvals `(org,school,status,created_at)`, jobs `(state,scheduled_for,lease_until)`, reports `(org,school,run_at)`. Do not index encrypted personal identifiers or expose cross-tenant search without a documented secure lookup plan.

---

## 6. Business lifecycle and transaction specifications

### 6.1 Admission confirmation (must precede physical FK decisions)

**Proposed states:** `DRAFT`, `SUBMITTED`, `UNDER_REVIEW`, `NEEDS_INFORMATION`, `EXAM_SCHEDULED`, `EXAM_RECORDED`, `APPROVED`, `READY_TO_CONFIRM`, `DUPLICATE_REVIEW`, `CONFIRMED`, `REJECTED`, `WITHDRAWN`, `CANCELLED`.

- State names are an illustrative machine-level vocabulary. School-configured stages can map to standard guarded state transitions; no single sequence is mandatory for every institution.
- `APPROVED` is not `CONFIRMED`. Confirmation requires all school-defined prerequisites and verified fee payment where required.
- If candidate matching yields unresolved possible duplicates, move to `DUPLICATE_REVIEW` **before** persisting a confirmed admission. Authorized reviewer links an existing tenant student or authorizes creation.
- Atomic finalization (candidate): check idempotency key and legal prerequisites; lock application and relevant numbering scope; resolve/link canonical student; allocate Admission Number; associate lawfully applicable GR register record; create school admission/enrollment; persist audit/outbox event; commit. GR association is **BLOCKED-GR** pending lawful semantics.
- If a retry arrives, return the prior confirmed business outcome and identifiers. Do not allocate again.
- A rejected applicant with failed marks can only be admitted through a separate authorized override, preserving failed marks, rubric version and mandatory reason.

### 6.2 Academic enrollment, transfer and readmission

- Enrollment rows hold school admission, year, class and section identity plus effective dates; never update a previous row merely to represent the new academic year.
- A transfer retains the same tenant student ID, records source/destination school/admissions, preserves prior-school GR references and fee liabilities and creates authorized destination records.
- Campus is *not* a mandatory enrollment FK until `OPEN-DM-01` is decided. School/campus assignment itself remains M:N.
- Readmission refers to prior admission and the new/renewed school admission context while retaining the permanent student. **GR entry reference cardinality is blocked until applicable register rules are verified**; do not hardcode a new or reused number.
- Concurrent promotion, withdrawal and transfer must serialize or detect stale state with optimistic concurrency and retry/approval. The valid overlap rules remain `OPEN-DM-03`.

### 6.3 Numbers and document issue

Proposed allocation sequence:

1. Determine authoritative organization, school, number type and currently valid format version from server-side state.
2. Verify request/idempotency key and whether business record already owns a number.
3. Lock the applicable numbering scheme/sequence transactionally (or employ a demonstrably equivalent atomic technique).
4. Advance numeric sequence and record rendered business value in a durable non-reusable allocation registry.
5. Atomically associate to intended business record where practicable. If transaction fails, retry safely; do **not** promise gapless sequence.
6. Maintain historical allocations and void numbers for cancellations; do not recycle them.
7. For imported GRs preserve original text and original owner; collision/normalization and lawful readmission associations require verification.

An issued fee receipt is a historical artifact; PDF regeneration should reproduce the issuance snapshot or explicitly record a corrected/copy version, never silently alter the original.

### 6.4 State transition integrity

| Domain | Provisional key states | Required gate |
|---|---|---|
| Payment | `RECORDED → PENDING_VERIFICATION → CONFIRMED` or `FAILED/REVERSED` | Verified channel evidence and idempotency |
| Allocation | `PROPOSED → APPLIED → REVERSED` | Confirmed funds, eligible obligation, same school and max amount |
| Receipt | `PREPARED → ISSUED → VOIDED/CORRECTED` | Verified payment and unique allocation; preserve issued number |
| Refund | `REQUESTED → APPROVED → DISBURSEMENT_PENDING → VERIFIED_COMPLETE` or `REJECTED/FAILED` | Verified actual payout; reconciliation |
| Approval | `PENDING → APPROVED/REJECTED/EXPIRED/CANCELLED` | Authorized approver and state revalidation; no double apply |
| Policy | `DRAFT → REVIEWED → PUBLISHED → RETIRED` | Validation, scope, effective period and required approval |
| Job | `QUEUED → LEASED/RUNNING → SUCCEEDED` or `RETRY/FAILED_PERMANENT` | Durable lease/idempotency, bounded retries, owner escalation |
| Import | `UPLOADED → MAPPED → VALIDATED → PREVIEWED → APPROVED → APPLIED` | Duplicate review; row-level results; never replay postings |

No state machine is final until its transition matrix is reviewed in the relevant technical-design gate.

---

## 7. Student-fee posting and reconciliation matrix — deliberately specified but NOT approved for execution

### 7.1 Two balances must not be conflated

1. **Student fee outstanding:** charges and permitted penalties less authorized discounts/waivers and *net applied* confirmed funds, with adjustments and reversals.
2. **Student unapplied funds/advance:** verified money collected but **not yet allocated** to obligations. It is real money, but is **not** automatically a concession or fee-settlement entry.

`receipt` is evidence of verified money collection; **issuing it must not reduce outstanding again** if payment allocation has already reduced the balance. `payment` is the collection fact; `payment_allocation` directs its application; `fee_ledger_entry` carries one authoritative signed effect per posted transaction.

**Proposed sign convention:** positive signed entry increases amount due; negative reduces amount due. Outstanding at school/student/obligation scope is the sum of correctly scoped posted economic effects. Advanced modeling may use separate allocation and cash sub-ledgers, but the same economic event must not double count.

### 7.2 Candidate financial event posting matrix

| Economic event | Candidate outstanding effect | Candidate unapplied-funds effect | Preconditions | Must not do | Status |
|---|---:|---:|---|---|---|
| Assess fee installment ₹10,000 | +₹10,000 | 0 | Published plan, unique charge intent | Duplicate charge on retry | PROPOSED |
| Assess permitted late penalty ₹30 | +₹30 | 0 | Applicable legal/policy rule, period not assessed already | Duplicate penalty | PROPOSED |
| Approve ₹500 concession | −₹500 | 0 | Eligible and within authority or approved | Treat cash shortfall as concession | PROPOSED |
| Record ₹9,000 payment, **not yet verified** | 0 | 0 | Record payment evidence/status | Issue receipt or allocate | PROPOSED |
| Confirm ₹9,000 payment | 0 | +₹9,000 | Verified collection, stable event ID | Treat all ₹9,000 as obligation payment without allocation | PROPOSED |
| Allocate ₹9,000 confirmed funds | −₹9,000 | −₹9,000 | Funds available and obligation due | Also reduce outstanding when receipt prints | PROPOSED |
| Issue verified-payment receipt | 0 | 0 | Payment confirmed, immutable receipt number | Post second credit to obligation | PROPOSED |
| Reverse ₹2,000 of valid allocation | +₹2,000 | +₹2,000 | Reversal references original, authorization | Delete earlier allocation | PROPOSED |
| Refund ₹2,000 of **unapplied advance** | 0 | −₹2,000 | Approved and payout verified | Re-open an already settled fee | PROPOSED |
| Reverse mistaken fee charge ₹1,000 | −₹1,000 | 0 | Audit/approval and reference to original | Overwrite original charge | PROPOSED |
| Refund because fee itself is cancelled | **OPEN** | **OPEN** | Reason-specific assessment correction/settlement | Automatically reinstate debt by default | BLOCKED-FIN |
| Refund of previously allocated money | **OPEN** | **OPEN** | Deallocation/charge cancellation sequence and verified payout | Double-credit or create hidden arrears | BLOCKED-FIN |
| Unverified bank/cheque reversal | **OPEN** | **OPEN** | Provider/bank reconciliation | Mark final before verification | BLOCKED-FIN |

**Illustrative reconciliation:** assessed ₹10,000; verified paid ₹9,000; allocated ₹9,000; no waiver → **outstanding ₹1,000**, unapplied ₹0. A legitimate ₹1,000 concession instead requires the appropriate authorization. A ₹9,000 *confirmed but unapplied* payment leaves obligation outstanding ₹10,000 and unapplied funds ₹9,000 until allocation. A receipt is not another credit.

### 7.3 Required posting invariants

- Each immutable economic effect has one unique posting source/key and one audit trail; compensating adjustments use new rows referencing originals.
- For each verified payment, `sum(active allocations) + unapplied amount + verified refunded amount` must reconcile to the confirmed amount, taking reversals into account. Precise signed formulation requires approved refund matrix.
- For each obligation, active net allocations must never exceed payable obligation after eligible concessions unless a separately authorized overpayment/advance arrangement exists.
- Enforce allocation ceilings under a DB transaction or serialized balance aggregate lock; a unique allocation key alone cannot stop concurrent over-allocation.
- All money must have currency and stable precision; do not use JS/Python binary floating point in currency calculations.
- Later fee policy edits do not rewrite already assessed obligation basis; formal authorized adjustment is a separate event.
- Financial evidence and audit facts survive reversals, cancellations and historical imports subject to lawful retention policies.
- **No complete financial migration until `OPEN-DM-07` has an approved posting matrix** including refunds, reversals, charge cancellation and overpayment.

### 7.4 Transaction scenarios with expected results

| Test | Input | Expected durable result |
|---|---|---|
| Partial payment | ₹10,000 charge; ₹9,000 verified and allocated | Outstanding ₹1,000; no concession record. |
| Over-limit concession | ₹10,000 charge; clerk max 5%; requests ₹1,000 waiver | Pending higher approval; no ledger reduction before approval. |
| Payment retry | Same verified provider event delivered 3 times | One confirmed payment; one set of allocations; eligible receipt once. |
| Concurrent allocation | Two workers allocate same ₹2,000 available payment | Combined net allocations ≤ ₹2,000. |
| Penalty rerun | Same school obligation, policy and assessment period twice | One financial charge and traceable repeated job attempt. |
| Refund not paid | Refund approved but bank disbursement pending | No `VERIFIED_COMPLETE` status; obligation effect unchanged unless separately justified. |
| Receipt correction | Receipt issued and later reversed | Original issued number and file still traceable; corrected/void event references it. |
| School transfer | Outstanding School A ₹1,000; student enters School B | School A still owns ₹1,000; School B records only its own charges. |
| Opening import | Import same approved opening-balance batch twice | One opening entry per approved row, no duplicate balance. |

---

## 8. Security architecture, protected data and audit rules

### 8.1 Authorization check matrix

| Operation | Required context | Mandatory checks | Typical audit |
|---|---|---|---|
| Read student profile | selected tenant + school/admission scope | tenant membership, assigned school, read-student permission | sensitive access where appropriate |
| Export student list | selected tenant, school set | explicit export permission, field minimization, school filter | export actor/scope/count |
| Confirm admission | tenant + target school | admissions permission, workflow prerequisites, identity review, no replay | approval/confirmation and policy IDs |
| Generate GR | tenant + school | authorized confirmed-admission operation, sequence ownership, legal rule | numbering allocation/GR action |
| Collect payment | tenant + school | collection permission, channel verification, separation of duties | payment confirmation/evidence |
| Grant concession/refund | tenant + school | role limit, escalation, requester/approver separation, current balance | mandatory reason and applied version |
| Approve on mobile | authenticated user + live request | current session/MFA, approval step right, current state, CSRF defense | immutable decision once |
| Run automated job | authorized service actor + tenant/school | validated worker scope, policy version, current business state | job attempt and relevant posted action |
| Download document | tenant, school, business object | object ownership, role permission, retention/issued visibility | access event as appropriate |
| Deliver scheduled report | report creator and recipient membership | fresh authorization for every included school, current consent/channel rights | delivery and download audit |

### 8.2 Sensitive-field classes

- **High sensitivity:** student and guardian identity, birth details, parent contacts, admission documents, uploaded certificates, access credentials and authentication recovery factors; minimize access and encryption exposure.
- **Financial restricted:** fee obligations, concessions, payments, refunds, receipt documents and payment evidence; scope by tenant and originating school.
- **Operational:** approval reasons, audit events, automation errors and import error rows may incidentally contain sensitive facts; store minimally and redact logs/exports.
- **Public or shareable:** school public information only when explicitly authorized; public-campus co-location does not make student data public.

### 8.3 Immutable records versus legal deletion

Propose append-only operational protections (DB grant separation, API deny-write, tamper-evident hashes/periodic checks if justified, backup controls). A deletion, correction or withdrawal request concerning personal data must be evaluated under verified legal retention and recordkeeping obligations. **Do not equate “append-only” with “retain every identifying field forever.”** Design pseudonymization/separation of personal identifiers without silently destroying legally required student/fee history.

### 8.4 Authentication details still open

Choose security-reviewed session storage, idle/absolute timeouts, Secure/HttpOnly/SameSite cookie settings, CSRF strategy for state-changing endpoints, MFA enrollment/recovery and step-up authentication, session revocation after role changes, credential hashing if self-hosted, rate limiting and support-access break-glass policy. Central login and privileged MFA are *approved requirements*; specific provider and algorithms are not.

---

## 9. Policy precedence, workflow approvals and job delivery

### 9.1 Deterministic policy resolution (proposed)

1. Compute legal applicability (jurisdiction, governing board, school type, effective date) from verified requirements.
2. Enforce non-overridable statutory and platform-security restrictions.
3. Resolve valid, approved school-specific policy over an organization/default policy where override is permitted.
4. Apply appropriate academic-year/effective-time scope **using a documented precedence table**; don't improvise tie-breaks.
5. Reject or escalate overlapping policies at the same priority with incompatible values rather than silently selecting the most recently edited.
6. Record published policy version(s), input digest and result for any consequential action.

**OPEN:** merging vs replacing policy settings, inheritance of concession caps, school/year specificity, multiple concurrent concessions and regulatory effective-date boundaries. Don't issue dependent fee-policy migrations until specified.

### 9.2 Shared approvals

Every request has a tenant, optional school scope, requesting actor, subject linkage, requested operation, reason and applicable policy version. Steps define authorities and escalation. Approver permissions are checked *at decision time*; workflow continuation revalidates current subject state. Two devices cannot independently approve one pending step to duplicate an effect. Denied requests preserve history. Sensitive exceptions require mandatory remarks. A trustee does not override statutory constraints.

### 9.3 Reliable jobs and outbox

Durable `domain_event` emitted within the relevant business transaction where feasible → `automation_job` scheduled → Python worker leases/claims → checks tenant/school and current state → performs idempotent action → records `job_attempt` and outcome. Crashes/retries use the same stable business idempotency key; bounded backoff and terminal failures appear in authorized Operations Inbox. Recurring schedules generate distinct occurrence keys. External email/SMS/WhatsApp delivery may be at least once or uncertain; use deduplication and reconciliation, **never promise exact-once external delivery**. Do not activate providers before F04 authorization.

---

## 10. Migration sequencing — design only, no execution

| Sequence | Intended logical capability | Dependency and acceptance | Explicit restriction |
|---|---|---|---|
| M00 | Migration framework / schema bookkeeping | Toolchain decision OPEN-DM-13; reversibility/recovery | No code or DDL authorized. |
| M01 | Organization, schools, campuses, assignments | Tenant FK constraints and shared-campus tests | No cross-tenant links. |
| M02 | Users, memberships, roles, sessions (foundation M1A/M1B; staged) | Tenant/school authorization, platform audit, authentication/MFA gates and default-deny tests | No insecure bootstrap; no auth implementation before G09. |
| M03 | Academic hierarchy and years (functional M2) | School-aligned FK and dated-history tests | No fixed board mapping. |
| M04 | Student, guardian, candidate application | Duplicate review/state gate and personal-data safeguards | No implicit merge. |
| M05 | Admissions, GR, enrollment, numbering | **BLOCKED-GR** until verified legal/cardinality/numbering details | No universal reissued GR assumption. |
| M06 | Fees: heads/plans/obligations | Fee policy precedence/precision and versioning | No retroactive silent recalculation. |
| M07 | Payments/allocations/ledger/receipts/refunds | **BLOCKED-FIN** until signed posting/overpayment/refund matrix approved | No double-counting or unverified receipts. |
| M08 | Policy, approvals, events/jobs | Precedence, authorizations, locking, outbox tests | No customer code execution. |
| M09 | Private documents, imports, reporting | Retention/provider plan, tenant-safe polymorphic links | No public object storage links. |
| M10 | Synthetic pilot data and end-to-end verification | Isolated 3-school/3,000-student acceptance criteria | No actual family notifications. |

The sequence is *illustrative dependency ordering*, not a development authorization. Where cyclic dependencies exist (e.g., policy_version referenced from admissions before policies are introduced), implement minimal stable foundations in an approved phased design or defer nonessential FK wiring; do not create invalid migrations. **Migrations may need forward-fix/backup restore rather than automatic rollback**, especially with MariaDB DDL.

### 10.1 Pre-migration acceptance gates

- Product Owner has accepted the relevant physical schema and transaction specs.
- Migration tool and MariaDB behavior tested in authorized local disposable database.
- Every FK/UNIQUE/INDEX matches selected collation, engine, nullability and lifecycle state.
- Privilege/isolation and concurrency tests documented; CI migration checks available.
- Backup/restore and migration rehearsal plan approved before touching valuable environments.
- Existing repository and Git restrictions obeyed; no agent stages/commits/pushes without explicit permission.

---

## 11. Verification matrix for a future authorized implementation

| Test family | Required cases | Pass condition |
|---|---|---|
| Tenant integrity | Cross-tenant FK attempts, guessed IDs, worker and export access | Rejected by structural/service defenses; no data leaked. |
| School integrity | Principal of A attempts B; shared campus; trustee multi-school | Access follows explicit scopes only. |
| Academic flexibility | Different GSEB/CBSE/CISCE hierarchy, rename, historic reports | No hardcoded stage/class mapping or overwritten history. |
| Identity and admissions | Repeated confirmation, similar student names, override failed exam | One canonical identity/approved exception; no duplicates. |
| GR/Admission/Receipt numbering | Parallel issuance, scheme change, imported GR, void | Unique correct school numbers; no reuse. |
| Enrollment history | Promotion, transfer, withdrawal, readmission, overlap exception | Valid dated records; old fees and register history remain. |
| Fee accounting | ₹10k/₹9k case; concessions; discounts; allocation concurrency | Outstanding correct; exact one economic effect. |
| Payments | Unverified UPI screenshot, cheque not cleared, duplicate gateway callback | No premature confirmation/receipt; no duplicate collections. |
| Refunds | Pending payout, overpayment, cancelled fee, reversal | Correct reason-specific posting, completion only after confirmation. |
| Policy applicability | Tenant vs school policy, date boundaries, statutory guardrail | Deterministic published version chosen; legal guardrail wins. |
| Approvals | Two approvers/devices, escalation, revocation mid-request | Effect occurs once; reauthorization and audit. |
| Automation | Worker crash, re-lease, duplicate job, failed external message | Idempotent business effect, visible failures, no false delivery claim. |
| Imports | Reimport same CSV, GR conflict, opening balances | Preview/errors, approved single posting, traceability. |
| Documents | Unauthorized URL/object ID, changed school role, LC/receipt copies | No leakage; issued artifact integrity. |
| Recovery | Backup restore, migration partial fail, power loss | Valid restored scope/financial data and auditable resolution. |
| Pilot | 3 fictional schools, ~3,000 student histories, no real recipients | Acceptance evidence and isolation. |

---

## 12. Unresolved gates and recommended disposition

| Gate | Decision / verification required | What it blocks | Suggested resolution method | Owner |
|---|---|---|---|---|
| G01 | GR entry vs admission association on readmission; import formats; permissible reuse/reissue | Register/admission hard FK and issuance SQL | Verify applicable Gujarat/board/register rules and school administration examples | Product Owner + legal/subject expert |
| G02 | Financial signed posting per event, refund causes, overpayment and allocation reversals | Ledger/payment/refund migrations | Approve complete posting matrix with numerical tests | Architecture + Product Owner |
| G03 | Allowed simultaneous enrollments, overlaps and academic-year boundaries | Enrollment uniqueness/temporal rules | Define permitted cases with school operators | Product Owner |
| G04 | Campus attribution to class/section/enrollment for Release 1 | Campus FKs below school | Pilot use case decision; keep school-campus M:N | Product Owner |
| G05 | Normalized academic levels vs flexible versioned unit tree | Academic hierarchy physical tables | Compare query complexity, editability, history, admin UX | Architecture |
| G06 | Pre-admission candidate representation and identity matching | Admission confirmation state machine | Explicit review queue and idempotent confirm tests | Architecture + Product Owner |
| G07 | Policy merge/replace, conflict tie-breaks, multiple fee concessions | Policy/fee assessment transitions | Deterministic decision table and adversarial examples | Architecture + Product Owner |
| G08 | INR precision, rounding, late-fee date/grace/holiday handling | Monetary calculations and penalty posting | Numerical test matrix + law verification | Architecture + subject expert |
| G09 | Auth/session/MFA/CSRF implementation and privacy design | Secure login code | Threat model and stack comparison | Security/architecture |
| G10 | Lease/claim/retry/backoff and external notification semantics | Worker implementation | MariaDB 11.8 concurrency experiments and idempotency tests | Backend architecture |
| G11 | ORM/database migration library and schema strategy | First DDL migration | Compare Python/MariaDB toolchains and test in disposable DB | Backend architecture |
| G12 | Hosting, private object storage, external providers, DR/retention | Production integration/deployment | Separate procurement, legal and security decision | Product Owner |
| G13 | Children’s personal data processing, retention, guardian permissions, deletion | Live data handling | Current authoritative DPDP/education-sector legal verification | Product Owner + qualified adviser |
| G14 | Cross-school fee exemption/settlement and financial ownership | Any balance transfer workflow | Explicit scenario policy; default retain origin-school liability | Product Owner |
| G15 | Exactly one authoritative source for approval subject links, tenant-safe polymorphic document links | Generic FK safety | Choose typed link table or verified allowlisted subject registry | Architecture/security |
| G16 | Canonical receipt grouping and handling of unapplied verified funds | Receipt/ledger physical link | Numerical payment/receipt scenarios | Product Owner + architecture |

**Priority:** Resolve G01, G02, G06, G07, G09, G11, G15 and G16 before approving dependent migrations. G03/G04/G05 are required before final academic schema. Other gates may proceed in parallel, but **none permits real student data or production launch until satisfied**.

### 12.1 Decisions this specification deliberately does **not** invent

No universal GR register practice, no fixed legal data-retention period, no mandated fee penalty amount, no final permission matrix, no final payment or messaging gateway, no hosting vendor, no automatic legal consent assumption, no exact database migration tool, no fixed policy merge semantics, no guaranteed gap-free sequences or exactly-once external delivery, and no production schema authorization.

---

## 13. Traceability to approved architecture

| Specification area | Approved decisions | Verification evidence required later |
|---|---|---|
| Tenant/school/campus | ADR-001/002, 003-A, 004-A-01/02, 004-B-01 | Tenant-safe FK, school scope tests. |
| Academic/year/enrollment | 003-A/003-C-STU, 004-A-03/04 | Historical placement tests. |
| Student/admission/GR | 003-C-ADM/STU, 004-A-03/05 | Identity review, numbering and register compliance. |
| Users/access | 003-B, E01/E03, 004-B-01/02/03 | MFA, privilege and direct ID access tests. |
| Audit/privacy | E04/E06, 004-B-04 | Append-only authorization, minimization, retention review. |
| Fees | 003-C-FEE, 004-C-01/02/03/04 | Posting, allocation, refund and reconciliation tests. |
| Configurations/approvals | D01/D03/D05/D06, 004-D-01/02/04 | Effective versions, escalation and rule resolution. |
| Automation | D02/D04, 004-D-03 | Worker retries, outbox and mobile inbox tests. |
| Files/reports | E05, F05, 004-E-02 | Secure document access and recipient rights. |
| API/migrations/pilot | F01/F02/F03/F04/F06, 004-E-01/03/04 | OpenAPI, migration rehearsals and synthetic pilot gates. |

---

## 14. Single-document delivery acceptance checklist

- [ ] Contains a candidate entity inventory, with explicit source-of-truth and `BLOCKED` status where required.
- [ ] Covers tenant, school, campus, academics, identity, admissions, General Register, student-fee finance, approvals, automation, files and imports.
- [ ] Describes individual fields/types and common templates, without falsely presenting executable DDL.
- [ ] Contains relationship multiplicity, cross-tenant school consistency and safe deletion history.
- [ ] Contains candidate uniqueness/index catalogue with concurrency limitations.
- [ ] Separates fee collection, allocation, outstanding reduction, unapplied funds, receipt evidence and refund causes.
- [ ] Prevents admission confirmation before duplicate review and prohibits automatic fuzzy merges.
- [ ] Preserves GR readmission ambiguity pending verification.
- [ ] Distinguishes approved invariants from technical proposals and external/legal open gates.
- [ ] Specifies migration and QA sequence without permitting SQL or Git operations.
- [ ] Clearly identifies implementation blockers, test cases and owner decisions.

**Delivery status:** Design document prepared for independent review. **Not** schema sign-off. No application code, database, repository or production modifications are authorized by this file.

---

## 15. Independent-review disposition and Checkpoint 004-F alignment

**Document status remains PROPOSED; no physical MariaDB schema or migration authorized.** Binding business decisions: 004-F-01 through 004-F-08. Earlier 94 approved decisions preserved. This section defines requirements for the next *technical* specification and does not silently approve its suggested columns.

### M1A corrections required before physical DDL

| Topic | Binding invariant | Proposed design candidate / unresolved engineering choice |
|---|---|---|
| Platform operator and support grant | Platform administration is separate; exceptional school-data access authorized, expiring, reasoned, audited and customer-visible (004-F-02) | **Recommended:** Separate `platform_operator` / `platform_role_assignment` + `support_access_grant` (customer-authorized, scoped, expiring, revocable); credential-free CLI/token bootstrap (pending PO acceptance). |
| Role scope | Release 1 `TENANT`/`SCHOOL` only (004-F-01); NULL school never grants authority by itself | **Recommended:** `role_assignment.scope_type` (`TENANT` \| `SCHOOL`) with `CHECK` consistency; repeat school rows; `role_permission` only (no `is_super_admin` bypass); ceiling & last-admin guards (pending PO acceptance). |
| Platform audit | Platform-wide events cannot inherit `organization_id NOT NULL` from the `TENANT` template | **Recommended (Option A):** Separate `platform_audit_event` / `platform_security_event` from tenant `audit_event` / `security_event` (`organization_id NOT NULL`); `app` DB role `INSERT`/`SELECT` only (pending PO acceptance). |
| Isolation | Every read/write/job/file checked by explicit authorized tenant and school context; tenant-safe FK relationships prevent cross-tenant writes | **Recommended:** Composite keys `(organization_id, id)` / `(organization_id, school_id, id)` + mandatory server-side `AuthContext` in repositories; fail closed (verify on MariaDB 11.8.10). |
| Database baseline | Migrations are controlled, repeatable and tested | **Recommended (`G11`):** SQLAlchemy 2.x + Alembic + PyMySQL (sync initially) on Python 3.13 / MariaDB 11.8; `BIGINT UNSIGNED` PKs, `DATETIME(6)` UTC, `utf8mb4_unicode_ci`, separate `migrator` vs `app` DB roles (pending PO acceptance & MariaDB verification). |
| CI / API | Migrations must be tested; frontend/backend contracts consistent | **Recommended:** `/api/v1` OpenAPI 3.1 contract, standard error/pagination/idempotency envelope; future CI update to trigger on `database/` and run MariaDB 11.8 integration tests (CI YAML untouched now). |

### Later-milestone correctness gates

- **Admissions:** Store typed core applicant details and validated versioned configurable fields before canonical student confirmation. Preliminary duplicate screening before confirmation-dependent payment; concurrency-safe finalization. A candidate pre-admission fee account/identity must support legally configurable refund or retention without rewriting existing postings. Parent-submitted applications remain OUT OF SCOPE (004-F-03/04).
- **Students:** Tenant-wide internal identity with masked cross-school matching and authorized record linking (004-F-05); optional campus placement with dated school-campus validation (004-F-07). Imported GRs occupy the same uniqueness namespace as generated numbers; stable series must not reset when display formats change.
- **Student finance:** An authoritative ledger must distinguish receivable outstanding from unapplied verified collections. A single `amount_signed` cannot be assumed to encode both effects; separate delta columns or sub-ledgers are candidates only. Final posting matrix (including pre-admission collections, advance funds, refunds, reversal, bounced instrument, penalties, opening balances) remains **BLOCKED-FIN**. No fee/ledger/receipt migration until accepted. Cumulative concession authority is approved (004-F-08); exact stacking rules remain open.
- **Approvals/jobs:** Immutable approved proposal and subject version; Trustee/Super Admin escalation with action-specific fallback (004-F-06); non-approval exception work items; lease owner/fencing/idempotent outcome and provider reconciliation before first relevant worker.
- **Policies/UX:** School-configured typed form/control schema, explainable policy preview and deterministic precedence; no unbounded JSON scripting. School/class/department permission expansion deferred.

### Remaining open gates (not inadvertently approved)

G01 readmission/GR legal checks; G02/G08/G16 signed posting/refund/rounding/fee stacking; G03–G06 academic, campus and candidate matching mechanics; G07 policy precedence; G09 auth/session and bootstrap; G10 job leasing/retries; G11 DB stack; G12/G13 production/provider/legal; G15 physical tenant FK strategy. Preserve OPEN markers in earlier sections until formally closed.

**Note on the earlier candidate table rows:** Any existing row suggesting unrestricted NULL role scope, a required student FK on *pre-admission* money, a universal single-delta finance ledger, or platform events with a compulsory tenant key is superseded by the guards above. Those rows must not be copied verbatim into migration code.

## 16. As built for M1A: audit, delegation and emergency suspension (migration `0004`, 7 December 2026)

This records what exists locally. Where it differs from the proposals above (§3.2, §3.6, §15), this section describes the schema. Column definitions: `backend/app/audit/models.py`, `backend/app/platform/models.py`, `backend/app/authz/models.py`.

| Table | Owner | Holds | Key integrity rules |
|---|---|---|---|
| `audit_event` | Organization | Changes to tenant data and uses of support access | `organization_id NOT NULL`; composite FKs to school and support grant; actor and outcome `CHECK`s |
| `security_event` | Organization | Refusals by connected actors; security-relevant changes | `organization_id NOT NULL`; composite FK to school; no actor FK |
| `platform_audit_event` | Platform | Privileged platform operations | `organization_id` optional |
| `platform_security_event` | Platform | Refusals by outsiders, platform and support | Claimed organization stored without FK |
| `delegation_source` | Organization | Which assignment a temporary assignment or support grant rests on | Composite FKs; exactly one dependent |
| `emergency_suspension` | Platform | Incident, reason, operator, release review | One active per user; release fields all set or all empty |
| `notification_obligation` | Organization | A customer notice still owed | Unique per organization, suspension and event; delivery not implemented |

Also: `school.contact_email`, `contact_phone`, `contact_address`; `support_access_grant.renews_grant_id`; `PLATFORM_SECURITY`; permission `audit.view`. `subject_kind`/`subject_id` and `policy_version_id` have no foreign key.

## 17. As built for M1A closure (migration `0005`, 8 December 2026)

| Table or change | Holds | Key integrity rules |
|---|---|---|
| `suspension_review` | One independent decision: `CONTINUE` or `RELEASE`, reason, time | Reviewer differs from suspender (`CHECK` with composite FK); no update or delete by application accounts |
| `recovery_case` | Request and decision to recover a sole administrator | Decider differs from requester and suspender; identity fixed at `NOT_VERIFIED`; one open case per suspension and organization; unique case reference |
| `emergency_suspension` | Adds `review_due_at`, `release_review_id` | Deadline at most 24 hours after creation; a release points to the releaser's own review |
| `notification_obligation` | Adds `recovery_case_id` and recovery event types | Unique per organization, suspension, event and case |
