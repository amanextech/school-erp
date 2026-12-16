# School ERP — Checkpoint 004 Integrated Data Design and Readiness Reference

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

**Classification:** Historical architecture and proposed design **reference**, not an approved replacement physical schema. The detailed logical blueprint, full field-level entity dictionary/relationship matrix, and Milestone 1 readiness review are preserved below, in full. Their original approval statuses and document IDs remain traceable. The old proposed MFA/TOTP rows are **superseded by AUTH-SEC-004** and must never be implemented.

## Current as-built versus proposed design (10 December 2026)

| Topic | As-built / current reported state | Future design state |
|---|---|---|
| AUTH + Trust shared foundation | Auth 001–021 and Trust 001–014 implemented; migrations through `0020`; verified-email administrator invitations, organization/school roles, support grants, shared approvals infrastructure | Additional academic/student/fee capabilities not delivered |
| Database | Shared MariaDB 11.8.10 development stack, SQLAlchemy/Alembic, separate least-privilege roles; latest source head `0020` | Student/Admission/GR/Fee candidate schema remains proposed; no mass migration of the 74 candidates |
| MFA | Standalone authenticator-app/TOTP removed by approved AUTH-SEC-004 (migration 0017) | Do not reintroduce historical MFA proposal |
| Approvals | Central service exists; production approval policy registry intentionally empty | Specific student/admission/fee policies require separate approvals |
| Persistent local databases | `school_erp_dev` reported `0005`; `school_erp_test` reported `0019` after INC-001 | No automatic upgrading merely to match repository head |
| Test safety | FOUNDATION-RCA-002 reported fail-closed disposable DB identities and gated migrations; full disposable verification 1,203 passed | Current working tree/CI corroboration under GIT-RECON-001 |

**Superseded snapshot.** The as-built table above records the state on 10 December 2026. The current implementation state is recorded only in [PROJECT-STATUS.md](completed-work/PROJECT-STATUS.md):
- Accepted persistent revision `0028`: 60 tables, including the configurable academic foundation.
- Candidate `0029`: policies, settings, approval rules and progression rules, awaiting acceptance.

## Expanded Foundation conceptual capabilities (15 December 2026, `PRODUCT-SCOPE-REVISION-001`)

**Classification: PROPOSED CONCEPTUAL DESIGN, not an approved or implemented physical schema.** Approved scope: [PRODUCT-SCOPE.md](PRODUCT-SCOPE.md#foundation-mvp-scope--revised-15-december-2026-product-scope-revision-001). Approved direction and pending decisions: [ARCHITECTURE-DECISIONS.md](ARCHITECTURE-DECISIONS.md#product-scope-revision-001--expanded-foundation-scope-and-shared-service-direction-15-december-2026). The concept names below are descriptive. Table names, columns, keys and cardinalities are settled only through Database and Backend implementation review, and each candidate migration is approved separately.

| Shared concept | Purpose | Builds on (as-built) | Used by |
|---|---|---|---|
| Typed institutional external identifier | Registration, tax, UDISE+, board and authority identifiers with issuer, validity and status; separate from internal codes | `organization`, `school` (`school_code` stays internal) | `TRUST-015`, `SCH-021` |
| Legal identity history | Effective-dated history of legal names and classifications; never rewritten | `organization.legal_name`, `school.legal_name` | `TRUST-015`, `SCH-021` |
| Institutional body / designation / appointment | Trust bodies and School committees; tenure, status, history; optional link to a membership; **no permission effect** | `organization_membership` (optional link only) | `SCH-028`, `TRUST-016`, `TRUST-015` representatives |
| Affiliation and recognition record | Actual affiliations, separate from starter-template choice | `academic_board` (optional reference); `school_academic_config.source_board_id` is **not** affiliation evidence | `SCH-022` |
| Document record / link / version (private) | Metadata in MariaDB, file bytes outside (`004-E-02`); integrity hash, verification, validity, renewal, retention | Matches the Part II `document_record` / `document_link` proposal; Platform `legal_document` is **not** reused | `SCH-029`, `TRUST-017`, `SCH-022`, `SCH-030`, later `ADM-004`, `STU-002` |
| Institutional branding profile (versioned) | Logos, letterhead, colours, signatory references; Trust and School ownership with inheritance; version recorded on generated documents | `organization` / `school` display names | `SCH-030`, `TRUST-019` |
| Numbering scheme / allocation | Matches the Part I §5.3 numbering model; reset, gap and void rules per scheme are still **OPEN** | — | `SCH-031`, `STU-018`, later `STU-004`, `STU-005`, `FEE-009` |
| Teaching language and medium association | Medium per configuration, class, section or stream; versioned with the configuration | `school_academic_config` hierarchy | `SCH-023` |
| Subject, curriculum offering, subject group | Stable subject identity; mandatory or elective offerings tied to a configuration version | `school_academic_config`, `academic_class`, `academic_stream`, `academic_department` | `SCH-024`, `TRUST-018`, `SCH-032` |
| Working pattern and shift | Effective-dated recurring schedules and operating time windows; calendar entries hold date-specific exceptions | `academic_year`, `academic_calendar_entry`, candidate `school_setting` | `SCH-027` |
| Campus building / room / facility type | Physical facilities under Campus ownership and shared-Campus authority | `campus`, `campus_administrator`, `school_campus_assignment` | `SCH-025`, `SCH-035` |
| Academic–Campus association | Optional, effective-dated link from academic units to assigned Campuses and facilities | `school_campus_assignment` | `SCH-035`, `SCH-026`, later `STU-017` |
| Annual capacity plan | Planned and approved capacity per year, class, section, stream or Campus; precedence pending `G-6` | `academic_section.capacity`, candidate `default_section_capacity` | `SCH-026`, later Admissions |
| Trust-owned template version | Copy-on-adoption reuse of academic configuration | `academic_template`, `academic_template_version` (product-seeded today) | `TRUST-018`, `SCH-032` |
| Import batch / row result | Matches the Part II proposal; service-layer application only | — | `SCH-034`, `OPS-010`, later `STU-008`, `FEE-012` |
| Readiness evaluation | Calculated on request from source records; never stored as editable flags | All of the above | `SCH-033`, later `TRUST-020` |

**Historical interpretation:** The readiness review dated 7 December said Milestone 1 access/security implementation was blocked. That judgment applied to the design at that date; later separately authorized implementation and testing occurred. It must not be used as a current blocker, nor interpreted as authorization for new Student/Fee schema.

## Navigation

- Part I — Logical blueprint (proposed domain relationships, constraints and review).
- Part II — Detailed entity dictionary (proposed fields, keys, relationships, state models and migration sequencing).
- Part III — Historical Milestone 1 readiness review (7 December assessment and suggested gates).


---

## Part I — Logical Blueprint (preserved source)

## School Management ERP — Logical MariaDB Database Blueprint

**Document ID:** SCHOOL-ERP-CP004-DATA-MODEL-R2
**Checkpoint:** 004 — Technical Design / Logical Data Model
**Date:** 7 December 2026
**Status:** **INDEPENDENTLY REVIEWED LOGICAL DESIGN — PROPOSED, PENDING OWNER ACCEPTANCE**

> **Superseded in part (AUTH-SEC-004, 9 December 2026):** every reference below to privileged MFA, authenticator-app/TOTP, MFA enrollment/recovery/step-up, `mfa_factor` or `mfa_challenge` is **superseded and removed**. Approved authentication is username/password, mobile OTP and email OTP with fresh reauthentication (password or a one-time code to the account's own verified email/mobile). Text below is kept as the historical record of the design at its date. See `docs/ARCHITECTURE-DECISIONS.md` (AUTH-SEC-004) and `docs/FOUNDATION-API-REFERENCE.md` (Part I; formerly `docs/AUTH-API-HANDOVER.md`).
**Scope:** Release 1 — Admissions, Student Management, Student Fee Management and essential shared capabilities
**Environment:** Shared MariaDB 11.8 development baseline; Python/FastAPI backend; Next.js frontend
**Source of truth for approved decisions:** `docs/ARCHITECTURE-DECISIONS.md`, `docs/PRODUCT-SCOPE.md`, `docs/AUTOMATION-PRINCIPLES.md`, `docs/IMPLEMENTATION-ROADMAP.md`
**Restrictions:** This file is a design deliverable. **No SQL DDL, migrations, Docker/database modification, application implementation, deployment, or Git operations are authorized.**

---

### 1. Executive summary

**R2 review note (7 December 2026):** This revision preserves the approved Checkpoint 003/004 requirements and corrects or clarifies proposed logical modeling around admission confirmation, register entry continuity, tenant-safe relationships, money/ledger posting, refunds, and policy/automation state. The revised *logical model is not a physical schema approval*. See Section 14 for the reviewed findings and remaining decisions.

This document turns the **21 approved Checkpoint 004 architecture decisions** and the earlier Checkpoint 003 requirements into a proposed **conceptual and logical relational model**. It intentionally does **not** claim that the exact tables, identifiers, constraints, libraries, indexes, or transaction algorithms are already approved. Those details must be reviewed before generating physical MariaDB schema.

#### Approved invariants (must not be changed by technical implementation)

1. **One shared MariaDB database** serves different customer organizations, with strict backend-enforced organization isolation and school-specific permissions (`004-A-01`, `004-B-01`).
2. Schools and campuses are **distinct** and connected by **tenant-scoped, history-preserving many-to-many assignments** (`004-A-02`).
3. A student has **one permanent internal identity within the tenant**; applications, school admissions, GR entries, enrollments and fees are distinct records (`004-A-03`, `004-A-04`).
4. Admission Numbers, GR Numbers and Receipt Numbers use **separate school-scoped transactional numbering registers** and non-reuse protection (`004-A-05`).
5. Configurable role assignments are scoped to tenant and schools; all access decisions are enforced on the **server**, including scheduled jobs, files and exports (`004-B-01`, `004-B-02`).
6. Central authentication, secure sessions, privileged MFA and **append-only sensitive audit records** are required (`004-B-03`, `004-B-04`).
7. An auditable **student-fee ledger** is authoritative; verified payments and their allocations are separate; corrections preserve original transactions (`004-C-01`–`004-C-04`).
8. Policy versions, centralized approval requests, **durable MariaDB jobs/events**, Python worker/scheduler, explicit policy precedence and safe retries are required (`004-D-01`–`004-D-04`).
9. FastAPI exposes versioned REST/OpenAPI contracts; file bytes are kept **outside MariaDB** with private scoped metadata; schema evolution uses controlled migrations (`004-E-01`–`004-E-04`).
10. MVP remains **Admissions, Student Management and Student Fees only**; three synthetic pilot schools (~3,000 fictional students), no full General Ledger or native mobile application.

#### Reading conventions

- **APPROVED:** Already authorized business or architecture constraint.
- **PROPOSED:** This document's recommended way to represent that constraint; **not yet authorized as a physical table**.
- **OPEN:** Requires technical design choice, external legal verification or Product Owner decision.
- Logical entity names use `snake_case` for clarity, **not final database naming**. A field tagged **PK** is an internal surrogate key; **FK** is a relationship candidate.
- All proposed tenant-owned entities have an `organization_id` or must be accessible only through a guaranteed tenant-scoped parent relationship. Where explicit `organization_id` is recommended on a child, the database and service layer must validate consistency; simply adding the column does not secure data.
- `school_id` means the authoritative school scope where applicable; a school reference never broadens a user's permissions.
- Dates are illustrative. Effective dates / intervals are logical concepts; exact inclusive/exclusive range convention is **OPEN**.

---

### 2. Logical domains and their relationships

| Domain | Primary responsibility | Representative logical entities | Primary approval references |
|---|---|---|---|
| Institution | Tenant, schools, campuses, academic hierarchy | `organization`, `school`, `campus`, `school_campus_assignment`, `academic_year`, `academic_level`, `class`, `section` | 003-A, 004-A-01/02/04 |
| Identity and access | Authentication, membership, rights, permission scopes | `user_account`, `organization_membership`, `role`, `permission`, `role_permission`, `role_assignment`, `session`, `mfa_factor` | 003-B, 004-B-01/02/03 |
| Admissions and students | Applications, students, school entry/exit, GR, enrollment history | `student`, `guardian`, `student_guardian`, `admission_application`, `admission_exam`, `school_admission`, `general_register_entry`, `academic_enrollment`, `withdrawal` | 003-C-ADM/STU, 004-A-03/04/05 |
| Student fees | Policies, assessed obligations, collections, allocation, reconciliation | `fee_head`, `fee_structure_version`, `student_fee_obligation`, `payment`, `payment_allocation`, `fee_ledger_entry`, `receipt`, `financial_adjustment`, `refund` | 003-C-FEE, 004-C-01/02/03/04 |
| Policies and operations | Configurable business rules, approvals, background automation, communications | `policy_definition`, `policy_version`, `approval_request`, `approval_decision`, `domain_event`, `automation_job`, `notification_delivery`, `scheduled_report` | 003-D, 004-D-01/02/03/04 |
| Governance and files | Secure documents, audits, imports, migration tracing | `document_record`, `document_link`, `audit_event`, `import_batch`, `import_row_result` | 003-E/F, 004-B-04, 004-E-02/03/04 |

**Important:** Domains are groupings **within one database**, not independent databases or independent security perimeters. Application-level naming may differ from these candidate logical entities.

#### 2.1 High-level conceptual relationship map

```mermaid
flowchart TD
  ORG[Organization / Tenant] --> SCH[Schools]
  ORG --> CAM[Campuses]
  SCH <-->|school_campus_assignment| CAM
  SCH --> AY[Academic Years]
  SCH --> HIER[Levels / Classes / Sections]
  ORG --> STU[Permanent Student]
  ORG --> APP[School Admission Applications]
  APP --> CAN[Candidate identity and duplicate resolution]
  CAN --> STU
  APP --> ADM[Confirmed School Admissions]
  STU --> ADM
  SCH --> ADM
  ADM --> GR[Applicable General Register Entry / reference]
  STU --> ENR[Academic-Year Enrollments]
  SCH --> ENR
  ENR --> OBL[Student Fee Obligations]
  OBL --> LED[Fee Ledger Entries]
  PAY[Verified Payments] --> ALLOC[Payment Allocations]
  ALLOC --> OBL
  PAY --> LED
  SCH --> POL[Policy Versions]
  POL --> OBL
  POL --> APR[Approval Requests]
  APR --> DEC[Approval Decisions]
  ORG --> AUD[Append-only Audit Events]
  ORG --> JOB[Durable Jobs / Events]
```

**Relationship caution:** The application can precede creation of a canonical `student`. A confirmation request must resolve or safely defer possible duplicate identities **before committing a final confirmed admission**. The register entry relationship is logically required, but the precise one-to-one versus controlled reuse/linkage semantics on lawful readmission are **OPEN**. The diagram omits optional associations to avoid clutter. For example, fee obligations may be associated with the student's **school admission** and academic year, not necessarily only a particular enrollment. The final attachment rules are reviewed in Section 8 and Open Questions.

---

### 3. Tenant, school, campus and academic hierarchy

#### 3.1 Entity catalogue — institution domain (PROPOSED)

| Entity | Logical purpose | Key fields / references (proposed) | Critical constraints |
|---|---|---|---|
| `organization` | Customer tenant, trust, society or standalone school owner | `id` PK, display/legal name, status, timezone, configuration | Stable tenant identity; never infer one tenant's scope from another tenant's school names |
| `school` | Independent administratively managed school | `id` PK, `organization_id` FK, school code, board affiliation(s), status | School belongs to exactly one tenant at a time in initial model; code uniqueness within tenant (proposed) |
| `campus` | Physical site / location | `id` PK, `organization_id` FK, campus name, address/location details, status | A campus can serve several schools **within that tenant**; physical co-location across different tenants never grants shared records |
| `school_campus_assignment` | Temporal many-to-many relation | `id` PK, `organization_id`, `school_id`, `campus_id`, valid-from/to, assignment status | Both school and campus must belong to same tenant; prevent conflicting duplicate active assignments; preserve changes |
| `academic_year` | School-defined calendar period | `id` PK, `organization_id`, `school_id`, `academic_config_id` FK, `year_code`, `name`, `starts_on`, `ends_on`, `status`, `calendar_timezone`, `calendar_settings_json` | Year is school-scoped; closed interval `ends_on >= starts_on`; activated in `0028` (`SCH-011`) |
| `academic_term` / `academic_calendar_entry` | Configurable terms and calendar events within an academic year | `id` PK, `organization_id`, `school_id`, `academic_year_id`, optional `academic_term_id`, dates, `status` | Term/entry dates bounded within parent year/term; activated in `0028` (`SCH-011`) |
| `academic_board` / `academic_template` / `academic_template_version` | Product-seeded starter board catalogues (`CBSE`, `CISCE`, `GSEB`) | `id` PK, codes, `version_number`, `structure_json`, `disclaimer` | Non-certified starter templates cloned into School-owned `school_academic_config`; activated in `0028` (`SCH-010`) |
| `school_academic_config` | Versioned, effective-dated School academic structure | `id` PK, `organization_id`, `school_id`, `config_code`, `version_number`, `effective_from`, `effective_to`, `is_locked_for_history`, `status` | Half-open `[effective_from, effective_to)`; preserves historical labels across academic years; activated in `0028` (`SCH-018`) |
| `academic_department` / `academic_stream` | School-owned departments and config-scoped optional streams | `id` PK, `organization_id`, `school_id`, optional `config_id`, codes, names, `department_name_snapshot`, `display_order`, `status` | Normalized; departments independent of class hierarchy; snapshot preserves historical names; activated in `0028` (`SCH-017`) |
| `academic_level` | School-configured hierarchy level (e.g., Primary) | `id` PK, `organization_id`, `school_id`, `config_id`, `parent_level_id`, `level_code`, `name`, `display_order`, effective dates | **No hardcoded stage/class board mapping**; cycle-checked parent FK; activated in `0028` (`SCH-012`) |
| `academic_class` | Configured school class/standard | `id` PK, `organization_id`, `school_id`, `config_id`, `level_id`, `department_id`, `department_name_snapshot`, `class_code`, `name`, `allows_streams`, effective dates | School-controlled identity and label; composite FKs enforce same School/config; activated in `0028` (`SCH-012`) |
| `academic_section` | Configured division for a class | `id` PK, `organization_id`, `school_id`, `config_id`, `class_id`, optional `stream_id`, `section_code`, `name`, `capacity`, effective dates | Section must reference a compatible class and optional stream in the same config; activated in `0028` (`SCH-012`) |
| `academic_progression_rule` | School-defined standard next-year paths | `id`, school, relevant source/destination class, version/scope | Must allow approved exceptions for repeat, skip, section changes |

**Candidate extension (not mandatory separate tables):** academic streams, mediums of instruction, departments and board affiliation history. Preserve configurability in logical design even if physical modeling chooses a generalized academic-unit model. A generalized tree is **not automatically approved** merely because it seems flexible.

#### 3.2 School/campus assignments

- A school may have **zero, one or several campus assignments** at configuration time, subject to activation validations decided later.
- A campus may host several schools; **school data never becomes campus data** merely because the physical address is shared.
- Assignment changes must not retroactively rewrite a student's campus location, a previously issued certificate or historical enrollment; historical snapshots/references may be needed.
- If the same property serves unrelated organizations, represent physical addresses independently unless cross-tenant shared-facility modeling receives separate authorization.
- **OPEN:** Whether enrollments/classes/sections and staff shifts must be tied to a campus in Release 1 or whether campus is only an organizational/location association. Avoid forcing every class to exactly one campus today.

#### 3.3 Academic-history principles

- Academic structure records must have stable internal identifiers and editable displayed names.
- Historical enrollments retain school, academic year, class, section, status and effective dates.
- A rename must not change the meaning of an issued historical record. Consider display snapshots or version references in physical design.
- Avoid destructive cascading deletes of historically referenced schools, academic levels, classes or sections.

---

### 4. Users, access permissions and authentication

#### 4.1 Logical identity and access entities (PROPOSED)

| Entity | Purpose | Proposed relationships / fields | Invariant |
|---|---|---|---|
| `user_account` | Login identity, potentially serving several institutions | `id`, login identifier, verified contact details, status | Identity is not itself permission to access an organization |
| `organization_membership` | Authorized user association with tenant | `id`, `organization_id`, `user_id`, status, invitation/acceptance dates | No tenant access without valid membership or explicitly authorized platform operation |
| `role` | Permission grouping, built-in or customer-configured | `id`, organization/global template scope, name, type, status | A job designation is not a role; customer roles cannot edit mandatory guardrails |
| `permission` | Atomic capability (action and resource) | `id`, stable permission code, description | Server-authoritative permission catalog, proposed to be versioned with code releases |
| `role_permission` | Mapping from role to permission | `role_id`, `permission_id`, constraints if supported | Only authorized administrators can change; retain audit and effective semantics |
| `role_assignment` | Assign role to member at tenant/school scope | `id`, membership, role, organization, optional school, dates, status | Trustee Super Admin can be tenant-wide; Principal Admin ordinarily scoped to assigned school(s) |
| `user_invitation` | Controlled invitation before registration/access | organization, intended email, intended role/scope, inviter, expiry, token reference, state | Verified acceptance and non-replay; no self-elevation |
| `session` | Server-managed authentication session | account, expiry/revocation, device metadata, last activity | Secure cookie, revocation and privilege changes reflected in access checks |
| `mfa_factor` / `mfa_challenge` | Privileged MFA enrollment and challenge | account, factor reference, lifecycle, verified dates | Sensitive secrets protected; exact MFA methods **OPEN** |

**Approved scope requirement (004-F-01):** Release 1 assignment scopes are tenant or school. **Proposed physical design:** one `role_assignment` per explicit school; an explicit `scope_type` discriminator differentiates tenant-wide grants from school grants. A NULL `school_id` alone never authorizes tenant-wide access; the final constraint and privilege checks require M1A design acceptance.

#### 4.2 Authorization algorithm — mandatory properties

For every user/API/job/document/report/export operation:

1. Authenticate the actor or service identity; validate session and relevant MFA state.
2. Resolve *one explicitly selected organization context*; do not trust an arbitrary client-supplied `organization_id`.
3. Verify membership and tenant scope; select permitted school(s) for the requested resource.
4. Enforce the specific permission for the **action** (read/update/approve/refund/export/configure).
5. Verify object ownership (`organization_id`, and `school_id` when applicable) **inside the database access path**, not just in a page navigation check.
6. For cross-school trustee operations, ensure each included school's scope is authorized; no silent fan-out to other tenants.
7. Log sensitive successes and denials without exposing unnecessary student data.

**Recommended defense in depth:** scoped repositories/service methods, consistent policy dependencies in FastAPI, composite foreign-key strategies or tenant cross-checks, integration tests for direct-object-reference attacks, and explicit allowlisted actions for workers. MariaDB does not automatically provide PostgreSQL-style row-level security for this use case; the application must enforce isolation reliably.

#### 4.3 Security decisions reserved for later

- Actual account identity provider, password-hashing strategy, session storage, rotation, CSRF strategy, MFA mechanism and recovery process.
- Exact permission catalog and separation-of-duties matrix, including whether a requester's higher privilege can ever allow same-actor approval (default: prohibit unauthorized self-approval).
- The minimum data access for AMANEX operational support; no general silent support access.

---

### 5. Students, guardians, admissions, GR and enrollment

#### 5.1 Logical student and admission entities (PROPOSED)

| Entity | Logical purpose | Key references and fields | Constraints / history |
|---|---|---|---|
| `student` | One persistent tenant-scoped human identity | `id` PK, organization, legal/display names, DOB or other approved identifiers, status | **Never use GR or Admission Number as PK**; no automatic merge on fuzzy matching |
| `guardian` | Parent/guardian identity and contact record | `id`, organization, names, contacts, contact preferences | A guardian may relate to multiple students; access/privacy are scoped |
| `student_guardian` | Many-to-many relationship and contact authority | organization, student, guardian, relationship, notification/legal flags, effective dates | Verify both parties are same tenant; handle changing custody/contact permissions carefully |
| `admission_application` | School application before confirmed admission | `id`, organization, school, applicant/student candidate, academic year, target class, stage, policy version | May exist before a canonical student record; document ownership and duplicate screening |
| `application_document_requirement` | Required-document checklist / state | application, requirement definition, status | Distinguish missing/verified/rejected; files linked through private metadata |
| `admission_exam` | Offline entrance exam schedule/results | application, required flag, scheduled/conducted times, max/obtained marks, calculated outcome, policy version | Exam is **offline**; passing derived automatically; override does not change original result |
| `admission_decision` | School admission decision with rationale | application, decision state, approval request, date, authority | Optional separate entity if workflow history not fully covered by central approvals |
| `school_admission` | Confirmed school-specific entry for permanent student | `id`, organization, school, student, application, confirmation date, status, admission number reference | Multiple school admissions over time; distinct from annual enrollment; confirmation cannot become final until canonical student linking and register assignment are safe |
| `general_register_entry` | School's legally significant register entry or register reference | `id`, organization, school, admission link/reference, GR number text, recorded date, historical import source, state | Every confirmed admission has an applicable GR association; do not force a new physical GR entry on readmission before applicable rules are verified; non-reuse for a different student |
| `academic_enrollment` | Student's school/class/section membership for an academic year | `id`, organization, student, school admission, academic year, class, section, effective dates, status | Separate records per year/transition; preserve prior entries |
| `student_transfer` | Formal transfer between schools in same trust | `id`, organization, student, originating/destination schools, approvals, effective date, state | Preserve originating school's GR and fees; destination admission/GR as applicable |
| `student_withdrawal` | Withdrawal workflow and LC/TC | `id`, organization, school admission, date, reason, fee-clearance snapshot, approval, document link | Preserve historical school admission, register and fee records |
| `student_readmission` | Returning-student relationship to previous admission | `id`, organization, student, prior admission, new admission, date, approval | Same permanent student; do not hardcode whether GR reuses or reissues |
| `promotion_batch` / `promotion_item` | Previewed and approved annual promotions | organization, school, source and destination year, per-student proposed placement, approval | Apply idempotently; individual repeat/skip/section exceptions remain visible |
| `numbering_scheme` / `numbering_allocation` | Admission/GR/receipt numbering controls | organization, school, `number_type`, format/version, next sequence, reserved/issued number, owner record | Independent registers, transactional locking/uniqueness, never reassign an issued number |

#### 5.2 Student identity is separate from all school records

```mermaid
flowchart TD
  S[student: internal ID within tenant]
  S --> A1[school_admission: School A, 2026]
  S --> A2[school_admission: School B, 2027]
  A1 --> G1[GR entry: School A reference]
  A2 --> G2[GR entry: School B reference]
  A1 --> E1[academic_enrollment: 2026 / Class 6]
  A2 --> E2[academic_enrollment: 2027 / Class 7]
  A1 --> W[Withdrawal / LC or TC]
  A1 -. prior admission linkage .-> R[Readmission review]
  R -. may result in .-> A3[Later school admission, if applicable]
  S --> A3
```

- The IDs shown on a UI (e.g., `STU-1001`, `GR-00051`) are **illustrative display values** and not necessarily DB primary keys.
- The student can be in School A, transfer within the same trust to School B, later withdraw and return. The **internal student identity remains unchanged**.
- A **new school admission** and an appropriate association with the General Register may be necessary for re-entry. Whether a new GR entry/number is required or an existing register reference can be retained is an explicit legal/administrative verification item. The model must not create duplicate GR numbers or falsely assume a new number on every readmission.
- Fees owed to School A do not automatically move to School B.

#### 5.3 Numbering model — integrity requirements

Use independent per-school numbering scheme families for at least:

| Number type | Associated entity | Example only | Scope / invariant |
|---|---|---|---|
| `ADMISSION` | `school_admission` | `ADM-2026-0042` | School-specific, generated automatically; not reused |
| `GR` | `general_register_entry` | `A/00051` | School register, persisted as text; not reused for a different student |
| `RECEIPT` | `receipt` | `REC-2026-0099` | School-specific, issued only under valid payment confirmation; never reused |

Recommended logical flow: validate configured format/version → lock the relevant sequence or use an equivalent atomic allocation strategy → reserve or allocate the next allowed number → record ownership and issuance state → commit required business changes atomically where feasible. A retry uses the same idempotency key/record rather than allocating a second number.

**Never:** `SELECT MAX(existing_number)+1` without concurrency protections; use GR text as a PK; reset a sequence casually on year change; recycle a number from an abandoned/voided issuance; overwrite an imported historical GR to conform to a new format.

**OPEN:** Legal GR reuse on readmission, allowance of original imported GRs with format exceptions, reservation expiry/void handling, permitted numbering gaps and exact year-reset policy. Avoid asserting gapless sequences; physical/business constraints may make that impractical.

#### 5.4 Application and admission lifecycle

Suggested states (PROPOSED labels; align with school-customized workflow):

`DRAFT → SUBMITTED → UNDER_REVIEW → [EXAM_SCHEDULED / EXAM_RECORDED] → APPROVED → CONFIRMED`

Other possible states: `NEEDS_INFORMATION`, `REJECTED`, `WITHDRAWN`, `CANCELLED`, `EXCEPTION_PENDING`.

- Schools configure allowed stage transitions, not one mandatory global workflow.
- Examination requirement is a configuration; offline marks are calculated against the **applicable policy version**.
- A failed applicant can receive an **authorized admission override** with mandatory remark; preserve raw marks, failing result and exception trail.
- Confirmation waits for required approvals, documents and **verified payment if required**.
- After confirmation, canonical student identification / duplicate review and admission/enrollment generation must be replay-safe.
- Potential duplicates route to review; do not silently merge or generate a second student.
- **OPEN:** Exact point at which a candidate `student` record is created for pre-admission matching. Confirmed requirement is only that canonical student identity and enrollment exist after successful confirmation.
- **R2 clarification:** `APPROVED` (admission decision), `READY_TO_CONFIRM` (all school requirements satisfied), and `CONFIRMED` (canonical identity/link, school admission, applicable GR association and enrollment committed) are distinct conceptual outcomes. Potential duplicate review blocks *finalization*, not necessarily an approved decision. These are proposed state names; the school-visible stage labels remain configurable. A failed atomic finalization remains retryable without duplicate numbers.

#### 5.5 Academic enrollment constraints (PROPOSED)

- Every enrollment references a student and school admission consistent with its tenant/school.
- The referenced academic year, class and section belong to that school and an applicable time range.
- Do not overwrite older enrollment rows on promotion or transfer.
- Proposed uniqueness: prevent two identical active enrollments for the same student, school and academic year; exact exceptions for dual enrollment, repeat or school overlap are **OPEN**.
- Keep enrollment events and effective dates sufficient to reproduce a historical certificate/fee assessment.

---

### 6. Student fee ledger, obligations, payments and adjustments

#### 6.1 Financial principle

**Approved:** The **student-fee transaction ledger** is the authoritative history. We are **not** introducing a full General Ledger. Each money-changing event must have an auditable immutable fact or a compensating transaction; editable balances must not become the source of truth.

#### 6.2 Logical fee entities (PROPOSED)

| Entity | Purpose | Key relationships / fields | Financial integrity rule |
|---|---|---|---|
| `fee_head` | School-configured fee category | organization, school, code, label, state, historical version/snapshot | Renaming does not rewrite historical documents |
| `fee_structure` | Fee plan for school/year/class/eligibility | organization, school, academic year, applicable classes/categories, status | Assignment governed by published policy |
| `fee_structure_version` / `fee_rule` | Effective-dated charge and calculation basis | structure, version, fee heads, amount/rule, valid period | Old assessed obligations remember applied version |
| `student_fee_assignment` | Eligibility/application of fee structure to student | student, school admission or enrollment, structure version, status | Avoid duplicate assignment on retry |
| `student_fee_obligation` | Specific charge/installment owed | student, organization, school, academic year, fee head, amount, due date, policy version, status | Stable assessment; do not silently mutate original amount |
| `fee_ledger_entry` | Immutable authoritative financial impact record | organization, school, student, obligation or account scope, type, signed amount or debit/credit, currency, source reference, effective/recorded time | Define exactly one posting per economic effect; reversal/adjustment adds new entry; unique source/idempotency |
| `payment` | Recorded collection independently of obligation allocation | organization, school, student/payer, amount, channel, verification status, external reference, received/confirmed dates | Only verified payment value becomes allocatable/receiptable |
| `payment_allocation` | Apply confirmed payment to obligations | payment, obligation, allocated amount, date, policy version, status | Amount allocated must not exceed confirmed available payment or obligation due |
| `receipt` | Persisted issued payment evidence | payment or appropriate verified collection grouping, school-scoped receipt number, PDF document link, issued/void state | Issued number never reused, corrections retain issued original |
| `concession_award` | Applicable fixed/% concession and approval | obligation/student, policy version, proposed/approved amount, approval request | Distinguish waiver from partial payment; limits enforced before effect |
| `late_fee_assessment` | Penalty calculation and basis | obligation, policy version, as-of date, amount, status | Idempotent per period/rule; subject to legal limits |
| `financial_adjustment` | Authorized correction or waiver | target source, adjustment kind, amount, reason, approval | Preserve original transaction and correction lineage |
| `refund` | Return of eligible verified paid funds | student/payment, requested/approved/disbursed amounts, method, disbursement proof, state | `COMPLETED` only after verified disbursement; determine separately whether an underlying obligation is reduced, reopened or unchanged |
| `opening_balance_import` | Existing amount due from legacy system | student, school, import batch, cutoff date, amount, approval | Opening balance enters fee ledger exactly once |
| `fee_reconciliation` | Optional derived consistency checkpoint | school, period, ledger totals, projection totals, discrepancy status | Never masks ledger discrepancy or edits source history |

**Design note:** Several financial entities may be represented as **ledger source events plus subtype records**; do not blindly create redundant balance-impact records. The physical design must define **one unambiguous posting rule** for each transaction type to prevent counting a payment, allocation or receipt twice. In particular, a confirmed payment and its allocations are distinct facts: the payment may increase available/unapplied funds, while allocations reduce specific obligations. The same rupees must not be credited twice. Receipt issuance is evidence, not an additional collection posting.

#### 6.3 Illustrative fee flow (not accounting journal specification)

1. School publishes fee rules for an academic year.
2. Student is assigned a fee structure, creating assessed installment **obligations** tied to the effective rule version.
3. A payment of ₹9,000 is recorded against ₹10,000 outstanding, then **verified**.
4. The allocation service applies ₹9,000 to eligible obligations according to school-configured priorities.
5. The student remains liable for ₹1,000. **No ₹1,000 concession was created.**
6. If an authorized person instead approves a ₹1,000 waiver/concession (10%), a distinct approved concession/adjustment entry reduces the obligation as permitted.
7. The ledger and balances reflect the actual events; no user overwrites the original ₹10,000 charge.

**Subtlety:** If the concession approval limit is 5% (₹500) on the obligation, a ₹1,000 requested concession must escalate to an appropriately authorized person **before posting**. The illustrative scenario is not a universal discount policy.

#### 6.4 Ledger posting model (PROPOSED: requires detailed specification)

Suggested entry classes: `CHARGE`, `LATE_FEE`, `CONCESSION`, `WAIVER`, `PAYMENT_APPLIED`, `PAYMENT_UNAPPLIED`, `REVERSAL`, `REFUND_EFFECT`, `OPENING_BALANCE`, `ADJUSTMENT`.

Proposed invariant for obligation-centric outstanding balance:

`Outstanding = posted charges + applicable penalties + opening obligations - concessions/waivers - net valid payment allocations + approved correcting debits/credits`

The exact debit/credit signs and whether refunds re-open obligations depend on refund context and require a formal posting matrix **before implementation**. A refund to a parent does not automatically mean a formerly paid fee becomes due again; the underlying cause (overpayment, withdrawal, reversal) matters.

- Store monetary values as exact decimal values in physical design; do not use floating-point for rupee calculations.
- Define rounding and tax/fee policy per applicable rules; no invented GST treatment or universal rounding convention.
- Prefer single DB transactions for posting a payment confirmation, allocation, ledger effects and receipt issuance, with idempotency protections.
- For asynchronous external bank/gateway events, record verified source event and reconcile before irreversible transitions.
- Define how unapplied verified payments/advances are represented; **OPEN**.
- **R2 clarification:** Never represent a refund automatically as both a payment reversal and a new charge. Refunds of overpayments, withdrawals, mistaken collections and reversals have different consequences; the posting matrix must specify the cause, obligation effect, available-funds effect and any receipt treatment.
- **R2 clarification:** A school's opening balance is an assessed historical obligation, not automatically an opening cash balance. Preserve original school liability and import provenance.
- Retain cross-school obligations under their original `school_id`; no automatic balance transfer on student transfer.

#### 6.5 Required financial safety checks

| Operation | Before accepting | State changes | Must never happen |
|---|---|---|---|
| Fee charge | Active applicable fee version, enrollment/admission scope, duplicate check | Obligation + one authoritative ledger posting | Duplicate charge on retry |
| Concession | Eligibility, role/amount limit, approval if needed | Approved concession + ledger impact | Treat payment shortfall as discount |
| Payment confirmation | Verified channel evidence, matching amount/reference, idempotency | Payment marked confirmed, postings/allocations as specified | Receipt from unverified screenshot |
| Allocation | Payment value available, obligation due, tenant/school match, school priority | Allocation and matching ledger effects | Over-allocation or wrong-school application |
| Late fee | Valid policy, legal permission, grace period, cap, existing assessment | Assessment plus unique ledger posting | Double penalty on repeat job |
| Refund | Approved eligibility, money available, requested method | Requested → approved → disbursed/verified | Mark complete on approval alone |
| Correction | Reason/authority, original link, valid net effect | Compensating transaction, audit event | Erase original ledger/receipt |

---

### 7. Configurable policies, approvals and durable automation

#### 7.1 Policy entities (PROPOSED)

| Entity | Role | Fields / references | Constraints |
|---|---|---|---|
| `policy_definition` | Named supported policy type | code, domain, schema/template version, available scopes | No user-supplied executable code |
| `policy_version` | Published or draft school/tenant rule | definition, organization, optional school/year, version, effective-from/to, structured validated parameters, status, approver | Immutable published history; explicit effective-date precedence |
| `policy_evaluation_record` | Record which policy resolved a consequential action | policy version(s), actor/service, school, input summary, outcome, reason | Keep audit without excessive sensitive data |
| `approval_request` | Central request for human authorization | organization/school, requested action, object reference, requester, reason, state, policy version, created/expiry dates | Authorization and separation-of-duties checks |
| `approval_step` | Multi-level approval requirements and ordering | request, sequence, role/authority, escalation status | Only authorized step approver can act |
| `approval_decision` | Append-only approve/reject/delegate decision | request/step, actor, choice, mandatory remark as appropriate, timestamp | No double-apply, immutable decision history |
| `domain_event` | Durable occurrence generated by transaction | ID, tenant, type, source ref, payload reference, occurred time, idempotency key | Persist with business transaction where appropriate |
| `automation_job` | Persistent work item for worker/scheduler | organization/school, event, job type, state, run-at, attempts, idempotency key, lease owner/expiry | Race-safe claiming; bounded retries; ownership on failures |
| `job_attempt` | Individual execution trace | job, attempt number, start/end, result and redacted error | No student PII in routine logs |
| `notification_template` | School-configurable message | scope, channel, language, version, content | English/Gujarati/Hindi and legal/channel constraints |
| `notification_delivery` | External send attempt/response | job, template, recipient reference, provider status, attempts | Suppress obsolete reminders after payment; deduplicate |
| `scheduled_report` | Reusable report subscription | creator/recipient, school scope, report type, schedule, policy | Recheck recipient access at delivery/open |
| `audit_event` | Append-only business/security audit | actor/service, action, scope, object, before/after reference, policy version, time, correlation ID | Protect against ordinary edits and limit exposed personal data |

#### 7.2 Policy precedence (approved direction, detailed tie-breaks OPEN)

1. Determine the **applicability** of mandatory regulations by jurisdiction, board, institution type and effective date.
2. Apply non-overridable legal and platform-security guardrails.
3. Among permitted configurable policies, resolve an explicitly published, valid **school-specific** policy over a broader approved organization/default policy where the policy type allows an override.
4. Record the version(s) selected and evaluation outcome.
5. If two policies at the same precedence level conflict, do **not** silently choose the latest edit. Surface the conflict for resolution using a specified, testable rule.

**OPEN:** School/year specificity ordering, effective-time boundary, multiple eligible concessions, override merge vs replace semantics, and precedence across school-specific and tenant-wide approval matrices.

#### 7.3 Shared approval workflow

```mermaid
flowchart LR
  R[Action requests exception] --> V{Eligible and approver available?}
  V -- No --> X[Reject / show reason]
  V -- Yes --> Q[Persist approval_request]
  Q --> I[Operations Inbox]
  I --> A{Authorized decision}
  A -- Reject --> Z[Preserve original state and audit]
  A -- Approve --> P[Persist decision once]
  P --> W[Queue safe workflow continuation]
  W --> C[Apply authorized change idempotently]
```

- The same central approval engine serves admissions exam exceptions, concessions, refunds, withdrawals and other controlled actions.
- Mobile and desktop act on the same central request; no duplicate approval from two devices.
- Requester/approver separation must be enforced when required; mandatory reason for sensitive overrides.
- An approved request must still revalidate the current business state before posting an effect (e.g., fee already paid, student already transferred).

#### 7.4 Job processing and transaction delivery

**Approved mechanism:** MariaDB-backed event/job records, Python worker, scheduler, retries, idempotency.

**R2 distinction:** A `domain_event` represents a business fact, a scheduled `automation_job` represents intended processing, and a `job_attempt` represents one execution attempt. Exactly-once *business effects* are achieved through transactional constraints and idempotent handlers, **not** by claiming exactly-once network delivery.

**PROPOSED safe execution sequence:**

1. Business transaction records its state change and corresponding durable event **atomically where feasible** (transactional outbox pattern candidate).
2. Worker claims a due job with concurrency-safe locking/lease semantics.
3. Worker re-evaluates tenant/school authorization context, applicable policy snapshot and latest business state.
4. Worker executes a short, replay-safe DB transaction; any external side effect is coordinated with durable send/receipt state.
5. Persist result; retry transient errors using bounded backoff; send permanent failure to an authorized Operations Inbox owner.
6. Logs contain correlation identifiers and minimized personal data.

**OPEN:** exact worker scheduler, `SKIP LOCKED`/lease approach supported by deployed MariaDB version, partitioning, backoff schedule, attempts, dead-letter states, provider delivery semantics. Do not promise true exactly-once external delivery; combine at-least-once processing with idempotent effects and provider reconciliation.

---

### 8. Files, PDFs, imports and reporting

#### 8.1 Private document representation (PROPOSED)

`document_record`: ID, organization, uploading actor/service, private storage key/reference, content type, size, integrity hash, purpose/type, original filename (safely handled), status, creation date, retention classification.

`document_link`: document ID, school scope if applicable, linked domain object type/key, relationship reason, authorization classification.

- Store **file bytes outside MariaDB**; only metadata and authorization references belong in MariaDB.
- Never expose unrestricted storage paths/URLs. Backend authorizes each upload, view, download and generated document request against tenant and school context.
- Treat generated receipts and LC/TC as issued historical artifacts, not replaceable live templates.
- Protect storage keys, scan/validate uploads as required, and preserve generated-document provenance.
- **OPEN:** production provider, encryption/key management, signed URL policy, retention, malware scanning approach, file-size limits and immutable storage options.

#### 8.2 Import and migration provenance (PROPOSED)

`import_batch` contains organization, school, type (`STUDENT`, `GR`, `OPENING_BALANCE`, etc.), source checksum, initiating actor, mapping version, dry-run/approved/committed state, and counts.

`import_row_result` records row reference, candidate match, validation errors, accepted/rejected state and target ID/reference, avoiding unnecessary sensitive duplication.

- Preview before commit and preserve per-row errors.
- Authorized approval is required by applicable school policy.
- Preserve imported GR history, opening balances and migration lineage.
- A re-upload of the same batch must not create duplicate financial/opening balance effects or students.
- Real data must not be copied into the three-school synthetic demo.

#### 8.3 Reports and derived views

- Trustee rollups may aggregate **permitted schools within the same tenant**.
- Principal reports are limited to assigned schools; data exports and scheduled emails follow the same authorization.
- Current balances may be calculated on demand or projected for performance; projections are **reconcilable with the authoritative ledger**.
- Report snapshots of sensitive data must retain access checks on retrieval, even after role changes.

---

### 9. Cross-tenant referential integrity and uniqueness

#### 9.1 Tenant scoping rules

A student of tenant T cannot be linked to school, guardian, payment, admission, campus, enrollment or document belonging to tenant U.

**R2 integrity requirement:** Whenever a child stores both `organization_id` and `school_id` or a parent reference, the implementation must make *mismatched tenant/school combinations structurally impossible or transactionally rejected*. Authorization middleware alone is insufficient to prevent bad internal jobs or direct database writes. Proposed solutions (subject to schema review) include composite tenant-aware candidate keys/FKs, constrained write services and explicit transactional validation. Untrusted generic `object_type/object_id` links need an authorized reference registry or per-type validation contract.

For every school-scoped entity, ensure its school belongs to its `organization_id` and the parent references share that same scope.

**PROPOSED physical safeguards to evaluate later:** tenant-scoped composite foreign keys, scoped repository methods, foreign-key indexes, defensive triggers only if justified, and automated tests. A bare `organization_id` column **without referential consistency constraints** is not sufficient.

#### 9.2 Logical uniqueness catalogue (PROPOSED, subject to exceptions)

| Subject | Candidate uniqueness rule | Notes |
|---|---|---|
| School code | `(organization_id, school_code)` | If school codes are used; scope/type OPEN |
| Campus assignment | No overlapping duplicate active `(organization_id, school_id, campus_id, interval)` | Temporal overlap validation may need application transactions |
| Academic year code | `(organization_id, school_id, academic_year_code)` | Avoid assuming same year ID across schools |
| Class/section code | School/year/configuration scoped unique code | Historical renames and effective dates complicate raw uniqueness |
| GR number | `(organization_id, school_id, normalized_gr_text)` | Normalization must not corrupt leading zeros, punctuation or legally significant text |
| Admission number | `(organization_id, school_id, admission_number)` | Non-reuse across changes to formatting scheme |
| Receipt number | `(organization_id, school_id, receipt_number)` | Issued numbers retained even after cancellation |
| Numbering allocation | Scheme + sequence and business owner / idempotency key | Concurrency and gaps handled explicitly |
| Enrollment | Prevent duplicate active assignment of same student to same school/year/class/section | Exact legitimate overlap exceptions OPEN |
| Financial external event | Provider + tenant + immutable provider event/reference | Provider reference semantics vary; avoid global assumptions |
| Payment allocation | Payment/obligation/allocation intent idempotency | Total must satisfy transactional limits, not just unique index |
| Job processing | Tenant + job type + source event + action idempotency key | Avoid duplicate side effects on retry |
| Original audit event | Unique immutable event ID | Append-only storage, correction as new audit event |

#### 9.3 Deletion and history

- Use explicit status/closure/supersession on referenced business entities rather than destructive deletion.
- Anonymization/erasure obligations require separate, legally verified policy; immutable history cannot be interpreted as an unconditional right to retain every personal attribute forever.
- Never `ON DELETE CASCADE` through financial, admissions, GR or audit chains without a carefully justified retention design.

---

### 10. Transaction boundaries and concurrency scenarios

| Scenario | Proposed atomic boundary | Failure / retry requirement |
|---|---|---|
| Confirm admission | Validate prerequisites, resolve duplicate candidate, link/create canonical student, then atomically finalize school admission, applicable GR association/number, enrollment and event | If duplicate review is required, do not mark final confirmation complete; retry returns the original outcome without duplicate student, GR or enrollment |
| Allocate school number | Lock/allocate correct school's type-specific numbering register; persist issuance owner | Competing requests cannot receive same number; never recycle issued IDs |
| Promote student batch | Per-student validated enrollment creation with batch tracking and approved exceptions | Rerunning batch does not create duplicate yearly enrollments; partial failures visible |
| Inter-school transfer | Authorized transfer transition, destination school admission, destination GR/allocation and enrollment, original-school closure/history | Preserve student identity and old-school liabilities; retry-safe |
| Record payment | Record incoming event/payment with source reference and verification state | Duplicate provider webhook/import cannot double-confirm |
| Confirm and apply payment | Verified payment, allocations, ledger impact, receipt issuance according to final posting matrix | No double allocation or duplicate receipt on concurrent workers |
| Grant concession | Validate limit/approval and current obligation; record adjustment and immutable ledger effect | Approved change applied at most once |
| Compute late fee | Resolve valid rule, existing assessment window/cap and unpaid basis | Scheduled repeated run does not create duplicate penalty |
| Refund | Approval and disbursement state machine, original payment relationship | No double disbursement; reconcile external status before completion |
| Approve request | Check state and authority; append decision; schedule continuation | Concurrent approvals cannot both perform the effect |
| Worker job | Claim durable work, process with idempotency, persist outcome | Crash and retry safe; external side effects reconciled |

**Important engineering caution:** Not every multi-step external interaction can occur in one MariaDB transaction. Use short DB transactions, durable states, idempotency keys and reconciliations across service boundaries. Final isolation level and lock algorithm are OPEN.

---

### 11. Proposed API/data ownership boundaries

| Capability | Backend ownership | Frontend responsibility |
|---|---|---|
| Tenant/school context | Validate actor's permitted tenant/school scope | Display only authorized selectable institutions |
| Admissions/exam | Validate stages, compute outcomes, authorize overrides and confirmation | Input, status, readable grades, exception request UI |
| Student/GR/enrollment | Preserve canonical identity, allocate numbers, enforce historical relationships | Search, import previews, transfers/promotions, records |
| Student fees | Compute charges/concessions/late fees, verify payments, post ledger/allocations | Payment initiation/recording, ledger views, receipts and reports |
| Approvals | Permission checks, state transitions and durable continuation | Responsive Operations Inbox and remarks |
| Policies | Validate, version, publish/evaluate policies | Simple configuration screens, preview and impacts |
| Automation | Durable jobs/events, retries, notification validation | Show statuses, failures and retry/escalation results |
| Documents | Authorize storage and download, generate PDFs | Upload/download controls, document viewers |

**Approved interface direction:** Versioned REST endpoints with OpenAPI and consistent validation/error shape (`004-E-01`). **Not yet decided:** exact URL version (`/api/v1`), resource names, pagination, schema generation, token/cookie deployment topology, error codes, API client strategy. Do not treat suggested paths as approved contracts.

---

### 12. Testing and pilot acceptance matrix

Three fictitious pilot schools (~1,200 GSEB, ~1,000 CBSE, ~800 CISCE); include distinct structures and policies. Test cases should include:

| Test family | Representative acceptance conditions |
|---|---|
| Tenant isolation | Tenant A staff cannot fetch Tenant B student, GR, fee, report, job, audit or document by guessing IDs |
| School scope | School A principal cannot access School B; trustee authorized for both can view permitted rollup |
| Shared campus | Two schools sharing a campus do not share students/fees/permissions automatically |
| Roles/MFA | Privilege elevation requires authorization; privileged authentication and session invalidation tested |
| Admission exam | Optional offline exam; configurable passing and text bands; failed-result override preserves original and mandatory remark |
| Confirmation | Required docs/payment/approvals checked; retries generate one canonical student/admission/enrollment |
| GR/admission numbering | Different school and number types; concurrency, format changes, imported GR, leading zeros, non-reuse |
| Student history | Transfer, promotion, withdrawal, readmission preserve identity, academic records and old fees |
| Fee concessions | ₹10,000 / 5% limit; unauthorized ₹1,000 waiver escalates; ₹9,000 partial payment leaves ₹1,000 due |
| Payment/receipt | Cash/cheque/bank/UPI/gateway verification rules; duplicate webhook yields one collection and receipt |
| Allocation/ledger | Partial/multi-head allocations reconcile to verified payments and immutable ledger entries |
| Penalty/refund | Repeated nightly penalty does not double charge; refund remains pending until disbursement verified |
| Automation | Job retries, worker crash, missed schedules, dead-letter escalation, duplicate notifications |
| Privacy | Privileged exports and documents respect access changes; synthetic data never contacts real families |
| Reports | School-scoped vs trustee roll-up and scheduled report delivery rechecks permissions |
| Migration | Bulk import preview/approval, duplicate handling, opening-balance idempotency |
| Recovery | Backup restore, migration rehearsal and pre-go-live review before any production authorization |

No test is represented as already executed by this proposed blueprint.

---

### 13. Technical design deliverables before SQL implementation

The next architecture pass should produce, for review:

1. **Entity dictionary:** final table/entity names, required/optional columns, data types, enumerations, business invariants and lifecycle states.
2. **Relationship matrix:** exact FK directions, multiplicity, tenant consistency, controlled deletion/retention and temporal rules.
3. **Financial posting matrix:** each transaction's signed ledger effect, allocation semantics, refunds/overpayments/adjustments, balancing and reconciliation; test examples.
4. **Numbering specification:** sequence lock/allocation, configured formats, import collision policy, retries, voids/gaps and GR regulatory exceptions.
5. **Authorization model:** permission catalog, scoped assignments, role inheritance, explicit organization selection, service actor rules and MFA/session plan.
6. **Policy and automation contract:** policy precedence, rule schemas, approval state machine, outbox/job schema, scheduler, retries and failure handling.
7. **API contracts:** OpenAPI endpoints and DTOs with authorization, validation and standard errors; stable frontend/backend responsibilities.
8. **Migration and recovery plan:** ordered migrations, backup/restore rehearsal, forward fixes, destructive-change avoidance, compatibility strategy.
9. **Security/privacy specification:** data classifications, retention/erasure, document access, secure logs, sensitive field encryption and legal verification list.
10. **Pilot and acceptance specification:** synthetic data creation, isolation checks, concurrency/finance regression tests and explicit go/no-go gates.

Only after approving the relevant technical specifications may a separate, scoped implementation prompt authorize Claude to create backend/database code or Antigravity to build frontend functionality.

---

### 14. Independent logical-design review and open questions (not yet approved)

#### 14.1 Review findings and dispositions (R2)

| ID | Severity | Finding from R1 | R2 action | Remaining gate |
|---|---|---|---|---|
| REVIEW-01 | High | Confirmation flow could be read as finalizing admission before resolving possible duplicate student identity. | Explicitly separate readiness/approval from final confirmation; atomic finalization follows identity review. | Specify state machine and concurrent confirmation behavior. |
| REVIEW-02 | High | Universal one-to-one physical GR entry per admission could conflict with lawful readmission register handling. | Require an applicable register association without pre-deciding whether a new GR entry/number is issued. | Verify applicable register rules before physical cardinality constraints. |
| REVIEW-03 | High | Payments, allocations and ledger entries could be implemented with duplicate economic effects. | Explicitly distinguish collection, unapplied funds, allocation and non-posting receipt evidence. | Approve transaction posting matrix and reconciliation examples. |
| REVIEW-04 | High | Refunds could be incorrectly treated as automatic re-openings of fees or duplicate reversals. | Require reason-dependent refund effect on obligation and available funds. | Posting matrix for overpayment, withdrawal, mistaken payment and payment reversal. |
| REVIEW-05 | High | Tenant columns and generic references alone do not enforce cross-tenant referential integrity. | Require structural/transactional tenant and school consistency as well as runtime authorization. | Select composite FK/constraint strategy and secure polymorphic links. |
| REVIEW-06 | Medium | Campus-to-class/enrollment location requirement is not decided. | Preserve many-to-many school-campus relationship without inventing mandatory campus-on-enrollment linkage. | Decide pilot campus attribution requirement before physical schema. |
| REVIEW-07 | Medium | Open technical policies for overlapping enrollments, precedence and fee calculations remain consequential. | Keep explicit OPEN identifiers and test-driven resolution. | Resolve before affected migrations/endpoints. |
| REVIEW-08 | Medium | Durable jobs could be mistaken for guaranteed exactly-once external delivery. | Clarify events/jobs/attempts and idempotent business effects versus external reconciliation. | Specify worker lease and provider semantics. |

**Review conclusion:** No identified reason to reverse the 21 approved Checkpoint 004 architecture decisions. The R2 logical model is **conditionally suitable as the input to detailed physical-schema design**, provided the high-severity open items above are resolved before their dependent SQL migrations. This is not sign-off for coding or migration execution.

#### 14.2 Open technical and regulatory decisions



| ID | Question | Why it matters | Proposed next action |
|---|---|---|---|
| OPEN-DM-01 | School/campus relationship to classes and enrollments | A student/class may be at multiple campuses | Decide campus dimension scope for MVP; preserve approved many-to-many school mapping |
| OPEN-DM-02 | Academic structure representation (normalized levels/classes or versioned tree) | Flexible hierarchy without confusing historic IDs | Compare models before physical schema |
| OPEN-DM-03 | Dual enrollment and overlapping dates | Transfers/readmissions can generate conflicts | Define valid overlap rules and academic-year transitions |
| OPEN-DM-04 | Student deduplication and pre-admission candidate identity | Prevent duplicate students without false merges | Design review queue and matching safeguards |
| OPEN-DM-05 | GR handling on readmission/import and local register regulations | Legal register history and numbering | Verify with applicable authoritative rules/qualified school experts |
| OPEN-DM-06 | Exact policy inheritance and conflict resolution | Prevent unpredictable fee/approval behavior | Design deterministic precedence with test cases |
| OPEN-DM-07 | Ledger posting and refund/overpayment accounting semantics | Prevent double counting and incorrect balances | Approve detailed posting matrix, still student-fee ledger not GL |
| OPEN-DM-08 | Money precision, rounding, penalty calendars and concessions | Regulatory and balance correctness | Define currency amount semantics and school/region constraints |
| OPEN-DM-09 | Auth provider, MFA, CSRF, sessions | Secure deployment and privileged access | Security design proposal |
| OPEN-DM-10 | Job leasing, retry semantics and notification delivery | Failures and duplicates | Durable job/outbox technical specification |
| OPEN-DM-11 | Production hosting, file storage and providers | Environment and operating cost | Defer commercial/platform selections until needed; no vendor invented |
| OPEN-DM-12 | Children's data privacy, record retention and deletion | Legal obligations and history preservation | Current authoritative legal review before live rollout |
| OPEN-DM-13 | DB library/ORM and migration tool | Schema/transaction implementation | Evaluate against Python/FastAPI/MariaDB baseline |
| OPEN-DM-14 | Tenant-wide vs school-specific fee exemptions/transfers | Liability ownership and policy scopes | Define explicit approval and settlement rules |

**No item in the OPEN register modifies an approved decision.** The goal is to ensure future implementation does not silently invent policies.

---

### 15. Traceability and ownership

| Blueprint section | Approved decision groups | Primary governing document |
|---|---|---|
| Institution and academics | 003-A, 004-A-01/02/04 | Architecture Decisions; Product Scope |
| Users, roles, authentication | 003-B, E01/E03, 004-B-01/02/03 | Architecture Decisions |
| Students, admissions, GR | 003-C-ADM/STU, 004-A-03/04/05 | Product Scope; Architecture Decisions |
| Student fees | 003-C-FEE, 004-C-01/02/03/04 | Product Scope; Architecture Decisions |
| Policies and approvals | 003-D, 004-D-01/02/04 | Automation Principles |
| Durable events/jobs | D02, 004-D-03 | Automation Principles |
| File security, audits and privacy | 003-E, 004-B-04, 004-E-02 | Architecture Decisions; Automation Principles |
| API and migrations | 004-E-01/03 | Architecture Decisions; Implementation Roadmap |
| Qualification | 003-F, 004-E-04 | Implementation Roadmap |

#### Review / approval state

- **Checkpoint 003 business architecture:** APPROVED; unchanged.
- **Checkpoint 004 decisions (21):** APPROVED; unchanged.
- **This logical entity catalogue, diagrams and suggested relationships:** **INDEPENDENTLY REVIEWED R2; PROPOSED, PENDING PRODUCT OWNER ACCEPTANCE**.
- **Physical MariaDB schema, migrations, FastAPI endpoints, application code, provider setup:** **NOT AUTHORIZED / NOT IMPLEMENTED BY THIS DOCUMENT**.
- **Next controlled gate:** Product Owner acceptance of reviewed R2 as the design baseline; resolve high-severity OPEN items and produce the entity dictionary, relationship matrix and financial posting matrix before authorizing affected physical SQL/schema implementation.

---

### 16. Post-review alignment — approved rules and unapproved technical responses

**Binding follow-up decisions:** 004-F-01–004-F-08 in `ARCHITECTURE-DECISIONS.md`. The 21 original Checkpoint 004 technical architecture decisions are preserved. This logical blueprint remains **proposed**, not physical DDL.

- **Platform/tenant access:** AMANEX support requires a time-limited, customer-visible, reasoned authorization. A platform identity has no automatic tenant business-data rights. Candidate design: separate platform grants/audit from tenant roles. No physical shape approved.
- **School permission scope:** Release 1 tenant/school grants, never implicit from `school_id=NULL`. Cross-school shared identities have masked duplicate matching and workflow-authorized detailed access; campus is an optional placement attribute, validated by dated school-campus assignment.
- **Admissions before student creation:** application-related fees may be collected before a permanent Student ID exists. A proposed application-linked finance identity would preserve obligations/payments/receipt history, then link on confirmation; decide physical relationships with the financial posting model before DDL. School-configurable disposition remains subject to applicable law.
- **Admission identity and numbering:** preliminary duplicate review before confirmation-dependent payment, replay-safe final duplicate verification, imported-number collision protection and independent stable numbering series with format versions are **required design outcomes**, with exact algorithms OPEN.
- **Fees:** cumulative concession limits are approved. One signed ledger column is insufficiently specified for both outstanding receivables and unapplied payments; a validated two-balance posting matrix and table shape are **BLOCKED-FIN** before fees development. Receipts do not independently post to balance.
- **Audit/automation:** platform-level events cannot be forced into tenant-only non-null organization keys. Define platform and tenant event ownership; define durable job owner/fencing, outcome idempotency and exception/work-item representation before the first implementation needing them.
- **Remaining guards:** API contract, tenant-safe data access, Next.js private cache isolation and MariaDB-backed CI are specification/acceptance gates, not implemented facts.

**Reference filename:** This aligned package uses `SCHOOL-ERP-CP004-LOGICAL-DATABASE-BLUEPRINT.md` (without `-R2` in the filename), retaining its R2 internal document identity.

---

## Part II — Entity Dictionary and Relationship Matrix (preserved source)

## School Management ERP — MariaDB Entity Dictionary & Relationship Matrix

**Document ID:** SCHOOL-ERP-CP004-PHYSICAL-DESIGN-SPEC-R1
**Issued:** 7 December 2026
**Status:** **PROPOSED DETAILED TECHNICAL DESIGN — NOT AN APPROVED PHYSICAL SCHEMA**

> **Superseded in part (AUTH-SEC-004, 9 December 2026):** every reference below to privileged MFA, authenticator-app/TOTP, MFA enrollment/recovery/step-up, `mfa_factor` or `mfa_challenge` is **superseded and removed**. Approved authentication is username/password, mobile OTP and email OTP with fresh reauthentication (password or a one-time code to the account's own verified email/mobile). Text below is kept as the historical record of the design at its date. See `docs/ARCHITECTURE-DECISIONS.md` (AUTH-SEC-004) and `docs/FOUNDATION-API-REFERENCE.md` (Part I; formerly `docs/AUTH-API-HANDOVER.md`).
**Scope:** Release 1: Admissions, Student Management, Student Fee Management and required shared foundations
**Technology baseline:** MariaDB 11.8 / Python FastAPI / Next.js
**Reference baseline:** `SCHOOL-ERP-CP004-LOGICAL-DATABASE-BLUEPRINT.md`; `ARCHITECTURE-DECISIONS.md` (Checkpoint 003, the original 21 approved Checkpoint 004 technical decisions, and 8 additional Checkpoint 004-F Product Owner decisions — without retroactively reclassifying the original 21 technical decisions as 29); `PRODUCT-SCOPE.md`; `AUTOMATION-PRINCIPLES.md`; `IMPLEMENTATION-ROADMAP.md`.
**Authority:** Product Owner approves business and architectural decisions. This document proposes implementation detail **for review**, not approval to implement.
**Safety boundary:** No SQL has been executed. This document authorizes **no** DDL, migrations, database updates, application code, deployments, repository/Git changes, live service integration or real-student data import.

---

### 1. Purpose, acceptance boundaries and how to read this document

This single specification brings together the *proposed* physical entity catalogue, field dictionary, relationship matrix, candidate indexes/constraints, domain state models, transaction and financial posting rules, data protection boundaries, failure cases, migration sequencing and unresolved approval gates. Its objective is to avoid a second document merely to explain how these pieces fit together.

The contents have three distinct statuses:

- **APPROVED INVARIANT:** A binding requirement already approved in Checkpoints 003/004. It cannot be reversed by selecting table names or libraries.
- **PROPOSED TECHNICAL DESIGN:** A coherent default for implementation planning. Table names, SQL types, FK/unique strategies, state names and indexes are **not** independently approved. Do not create migrations from them until the design gate is accepted.
- **OPEN / BLOCKED:** A consequential decision or statutory interpretation remains unresolved. Such a row is deliberately *not* a permission to guess. It blocks the specific dependent schema/behavior, not unrelated planning.

#### 1.1 Non-negotiable approved invariants

1. One shared MariaDB database, strict organization/tenant isolation and school-scoped server authorization (004-A-01, 004-B-01).
2. Separate schools and campuses, with historical tenant-scoped many-to-many assignments (004-A-02).
3. One permanent student identity **per tenant**; separate application, school admission, register record and academic-year enrollment histories (004-A-03/04).
4. Separate transactional, school-scoped, non-reusing Admission, GR and Receipt Number registries (004-A-05). GR issuance/reuse on lawful readmission remains subject to authoritative rule verification.
5. Configurable roles and school-scoped membership, central authentication with privileged MFA, append-only sensitive audit (004-B-02/03/04).
6. An authoritative student-fee ledger; verified payments separate from allocations; original records preserved on corrections; effective-dated assessment rules (004-C-01/02/03/04).
7. Structured, versioned school policies, one shared approval service, durable MariaDB events/jobs processed by Python worker/scheduler and deterministic legally compliant precedence (004-D-01/02/03/04).
8. Versioned REST/OpenAPI, private file bytes outside MariaDB, ordered controlled migrations and incremental synthetic pilot acceptance (004-E-01/02/03/04).
9. Release 1 modules only: Admissions, Student Management, Student Fees. No general ledger, academic exam delivery or native apps.

#### 1.1.1 Complete Checkpoint 004 decision crosswalk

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

#### 1.2 Proposed conventions, not product decisions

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

#### 1.3 Common column templates (expanded by reference in dictionaries)

| Template | Proposed fields | Applies to | Important notes |
|---|---|---|---|
| `TENANT` | `id BIGINT UNSIGNED PK`, `organization_id BIGINT UNSIGNED NOT NULL`, `created_at DATETIME(6) NOT NULL`, `created_by_user_id BIGINT UNSIGNED NULL` | Tenant-owned mutable records | `organization_id` must be validated structurally; creator can be service actor instead of a user. |
| `SCHOOL` | `TENANT` + `school_id BIGINT UNSIGNED NOT NULL` | School-owned records | Scope both school ID **and** tenant key. |
| `VERSIONED` | `version_no INT UNSIGNED`, `effective_from DATETIME(6)`, `effective_to DATETIME(6) NULL`, `status VARCHAR(32)` | Configured policies, numbering formats | No overlapping *published* intervals for the same applicability unless formally defined. |
| `AUDIT-CONTEXT` | `actor_type VARCHAR(16)`, `actor_id VARCHAR(100) NULL`, `correlation_id CHAR(36)`, `occurred_at DATETIME(6)` | Immutable events | Avoid raw personal data and secrets in before/after payloads. |
| `LIFECYCLE` | `status VARCHAR(32)`, `updated_at DATETIME(6)`, `row_version INT UNSIGNED` | Mutable stateful tables | Optimistic concurrency optional; don't use on append-only facts to overwrite history. |

Where a table below lists `TENANT` or `SCHOOL`, it incorporates the listed template fields. A global `user_account` and permission catalog are explicit exceptions and must never provide implicit access to any tenant.

---

### 2. Proposed domain architecture and entity register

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

#### 2.1 Critical model split points

- `student` is independent of `admission_application`, `school_admission`, `general_register_entry` and `academic_enrollment`. An unconfirmed application can exist without a canonical student record.
- `general_register_entry` and `admission_register_link` deliberately separate a register's legally relevant record from an admission. This **does not** approve reusing a GR Number; the linkage/cardinality is blocked on legal verification.
- `payment` is a verified money collection, `payment_allocation` describes application to obligations, `receipt` is evidence of verified collection, and `fee_ledger_entry` represents the *sole authoritative economic effects*. **Do not post both payment and allocation as two deductions for the same rupees.**
- `user_account` may exist outside a tenant. Only `organization_membership` and scoped role assignments confer authorized institution access.
- Generic `subject_kind`/`subject_id` columns are proposed for heterogeneous workflows; **they are not real foreign keys**. The physical design must specify an allowlisted type registry and transactionally validate subject organization/school, or replace them with typed linkage tables.
- School configuration is not arbitrary SQL or code execution. Policies are versioned structured data interpreted by approved services.

---

### 3. Proposed entity dictionaries — field-level baseline

Each row below identifies a *candidate* table, common-field template, required relationship/data columns and invariants. Where data type is `VARBINARY(...)`, the precise length, envelope encryption and key management are **OPEN**, not executable SQL. Business JSON types are only for validated variable configuration/payloads; critical FK, amounts, workflow state and tenant scope stay relational.

#### 3.1 Institution & academic structure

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

#### 3.2 Identity, roles & security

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

#### 3.3 Students, admissions & GR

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

#### 3.4 Student fee obligations & money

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

#### 3.5 Policies, approvals & automation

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

#### 3.6 Documents, audit & imports

| Candidate table | Common fields | Additional proposed columns | Key checks / status |
|---|---|---|---|
| `document_record` | `TENANT` | storage_provider_key VARCHAR(80); object_key VARCHAR(512); sha256 CHAR(64); mime_type VARCHAR(160); size_bytes BIGINT; purpose VARCHAR(80); retention_code VARCHAR(80) | **PROPOSED**. Private storage; backend authorization at every access; issued receipts/LC immutable provenance. |
| `document_link` | `TENANT` | document_id FK; school_id FK NULL; subject_kind VARCHAR(50); subject_id BIGINT; relationship_code VARCHAR(80) | **PROPOSED**. Polymorphic subject resolver verifies scope; generic links alone cannot enforce FK. |
| `audit_event` | `TENANT` | school_id FK NULL; actor_kind VARCHAR(24); actor_id VARCHAR(100); action_code VARCHAR(100); subject_kind VARCHAR(50); subject_id BIGINT; policy_version_id FK NULL; changed_fields_redacted JSON; occurred_at DATETIME | **PROPOSED**. Tenant-scoped append-only (`INSERT`/`SELECT` only for `app` DB role); platform events stored separately in `platform_audit_event` (Option A). |
| `import_batch` | `TENANT` | school_id FK NULL; import_kind VARCHAR(40); source_sha256 CHAR(64); mapping_version INT; requested_by FK; approved_by FK NULL; batch_status VARCHAR(24) | **PROPOSED**. Preview validation; approvals; no duplicate committed batch effects. |
| `import_row_result` | `TENANT` | import_batch_id FK; source_row_no INT; status VARCHAR(24); target_kind VARCHAR(50) NULL; target_id BIGINT NULL; error_codes_json JSON NULL | **PROPOSED**. Unique batch+row; minimal sensitive duplication; retry-safe migrations. |

#### 3.7 Column, retention and naming decisions still to finalize

1. UUID versus `BIGINT` surrogate identity, `AUTO_INCREMENT` allocation behavior in multi-instance services, and identifier exposure in API URLs.
2. SQL VARCHAR collation and Unicode normalization for legally significant GR numbers; preserve original entered/imported spelling and leading zeros while defining an independent safe comparison rule, if permitted.
3. Exact `JSON` use and validation (MariaDB treats `JSON` as a compatibility alias with relevant constraints; verify actual 11.8 behavior). No personal/financial foreign keys hidden in JSON.
4. `created_by_user_id` on automated actions must allow a service actor and contain tenant-safe linkage. Prefer `actor_type` plus actor reference where necessary.
5. Currency support and scale, signed amounts, maximum amounts and negative-value restrictions. `DECIMAL(18,2)` is a proposal appropriate for INR amounts, not an approved universal monetary representation.
6. Nullable status/time columns reflect valid lifecycle stage. Published/confirmed rows impose stricter checks than drafts; do not force incomplete applications to carry confirmed-only columns.
7. Record retention, pseudonymization, deletion and audit redaction must be reconciled with applicable Indian student-data rules; immutable *economic effect* does not automatically justify eternal retention of all personally identifying details.
8. Versioned names/labels should snapshot the values printed on original receipts, certificates and fee assessments; a later rename cannot rewrite issued evidence.

---

### 4. Relationship matrix — multiplicity, tenant boundary and delete behavior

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

#### 4.1 Required tenant-safe foreign-key pattern (proposal)

For a tenant-owned parent `school (id, organization_id)`, consider a unique candidate key `(organization_id, id)` and a child FK from `(organization_id, school_id)` to that key. Apply the same idea to student, admission, academic year, payment/obligation and other cross-tenant sensitive references. MariaDB FK and index syntax/engine support must be tested using **non-production scratch design validation only after separately authorized execution**.

**Important:** Tenant equality is necessary but not sufficient for school equality. For example, a school-A fee obligation may not be allocated a school-B payment merely because both schools share the same tenant. Implement candidate `(organization_id, school_id, id)` parent keys (or equivalent validated transactional constraints) for school-scoped relationships. Include class/section compatibility checks that cannot be represented as simple FK equality where additional columns are required.

**Never** rely on a globally unique `id` alone as justification for accepting client-supplied identifiers without tenant/school scoped authorization. An untrusted `organization_id` in a URL or JSON payload does not grant access.

#### 4.2 Temporal relationships and nullable scope

- Dated assignments/policies use explicit `valid_from` and an **exclusive** proposed `valid_to` convention for temporal comparison. This is a proposal; choose one convention across all domains before physical migration.
- Null school scope is allowed on some tenant-wide roles/policies/audits; authorize tenant-wide scope by permission plus membership rather than interpreting `NULL` as universal access.
- A platform-wide event is not automatically a tenant-owned event. Separate platform audit/telemetry from tenant audit visibility.
- Preserve historical academic and enrollment associations even if a school renames its classes or a campus closes.
- Polymorphic `subject_kind`/`subject_id` uses an allowlisted target registry and explicit foreign-entity scope validation **on every create/read/action**; prefer typed association rows for sensitive links if FK enforcement is not otherwise demonstrable.

---

### 5. Candidate uniqueness constraints and indexes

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

### 6. Business lifecycle and transaction specifications

#### 6.1 Admission confirmation (must precede physical FK decisions)

**Proposed states:** `DRAFT`, `SUBMITTED`, `UNDER_REVIEW`, `NEEDS_INFORMATION`, `EXAM_SCHEDULED`, `EXAM_RECORDED`, `APPROVED`, `READY_TO_CONFIRM`, `DUPLICATE_REVIEW`, `CONFIRMED`, `REJECTED`, `WITHDRAWN`, `CANCELLED`.

- State names are an illustrative machine-level vocabulary. School-configured stages can map to standard guarded state transitions; no single sequence is mandatory for every institution.
- `APPROVED` is not `CONFIRMED`. Confirmation requires all school-defined prerequisites and verified fee payment where required.
- If candidate matching yields unresolved possible duplicates, move to `DUPLICATE_REVIEW` **before** persisting a confirmed admission. Authorized reviewer links an existing tenant student or authorizes creation.
- Atomic finalization (candidate): check idempotency key and legal prerequisites; lock application and relevant numbering scope; resolve/link canonical student; allocate Admission Number; associate lawfully applicable GR register record; create school admission/enrollment; persist audit/outbox event; commit. GR association is **BLOCKED-GR** pending lawful semantics.
- If a retry arrives, return the prior confirmed business outcome and identifiers. Do not allocate again.
- A rejected applicant with failed marks can only be admitted through a separate authorized override, preserving failed marks, rubric version and mandatory reason.

#### 6.2 Academic enrollment, transfer and readmission

- Enrollment rows hold school admission, year, class and section identity plus effective dates; never update a previous row merely to represent the new academic year.
- A transfer retains the same tenant student ID, records source/destination school/admissions, preserves prior-school GR references and fee liabilities and creates authorized destination records.
- Campus is *not* a mandatory enrollment FK until `OPEN-DM-01` is decided. School/campus assignment itself remains M:N.
- Readmission refers to prior admission and the new/renewed school admission context while retaining the permanent student. **GR entry reference cardinality is blocked until applicable register rules are verified**; do not hardcode a new or reused number.
- Concurrent promotion, withdrawal and transfer must serialize or detect stale state with optimistic concurrency and retry/approval. The valid overlap rules remain `OPEN-DM-03`.

#### 6.3 Numbers and document issue

Proposed allocation sequence:

1. Determine authoritative organization, school, number type and currently valid format version from server-side state.
2. Verify request/idempotency key and whether business record already owns a number.
3. Lock the applicable numbering scheme/sequence transactionally (or employ a demonstrably equivalent atomic technique).
4. Advance numeric sequence and record rendered business value in a durable non-reusable allocation registry.
5. Atomically associate to intended business record where practicable. If transaction fails, retry safely; do **not** promise gapless sequence.
6. Maintain historical allocations and void numbers for cancellations; do not recycle them.
7. For imported GRs preserve original text and original owner; collision/normalization and lawful readmission associations require verification.

An issued fee receipt is a historical artifact; PDF regeneration should reproduce the issuance snapshot or explicitly record a corrected/copy version, never silently alter the original.

#### 6.4 State transition integrity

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

### 7. Student-fee posting and reconciliation matrix — deliberately specified but NOT approved for execution

#### 7.1 Two balances must not be conflated

1. **Student fee outstanding:** charges and permitted penalties less authorized discounts/waivers and *net applied* confirmed funds, with adjustments and reversals.
2. **Student unapplied funds/advance:** verified money collected but **not yet allocated** to obligations. It is real money, but is **not** automatically a concession or fee-settlement entry.

`receipt` is evidence of verified money collection; **issuing it must not reduce outstanding again** if payment allocation has already reduced the balance. `payment` is the collection fact; `payment_allocation` directs its application; `fee_ledger_entry` carries one authoritative signed effect per posted transaction.

**Proposed sign convention:** positive signed entry increases amount due; negative reduces amount due. Outstanding at school/student/obligation scope is the sum of correctly scoped posted economic effects. Advanced modeling may use separate allocation and cash sub-ledgers, but the same economic event must not double count.

#### 7.2 Candidate financial event posting matrix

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

#### 7.3 Required posting invariants

- Each immutable economic effect has one unique posting source/key and one audit trail; compensating adjustments use new rows referencing originals.
- For each verified payment, `sum(active allocations) + unapplied amount + verified refunded amount` must reconcile to the confirmed amount, taking reversals into account. Precise signed formulation requires approved refund matrix.
- For each obligation, active net allocations must never exceed payable obligation after eligible concessions unless a separately authorized overpayment/advance arrangement exists.
- Enforce allocation ceilings under a DB transaction or serialized balance aggregate lock; a unique allocation key alone cannot stop concurrent over-allocation.
- All money must have currency and stable precision; do not use JS/Python binary floating point in currency calculations.
- Later fee policy edits do not rewrite already assessed obligation basis; formal authorized adjustment is a separate event.
- Financial evidence and audit facts survive reversals, cancellations and historical imports subject to lawful retention policies.
- **No complete financial migration until `OPEN-DM-07` has an approved posting matrix** including refunds, reversals, charge cancellation and overpayment.

#### 7.4 Transaction scenarios with expected results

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

### 8. Security architecture, protected data and audit rules

#### 8.1 Authorization check matrix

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

#### 8.2 Sensitive-field classes

- **High sensitivity:** student and guardian identity, birth details, parent contacts, admission documents, uploaded certificates, access credentials and authentication recovery factors; minimize access and encryption exposure.
- **Financial restricted:** fee obligations, concessions, payments, refunds, receipt documents and payment evidence; scope by tenant and originating school.
- **Operational:** approval reasons, audit events, automation errors and import error rows may incidentally contain sensitive facts; store minimally and redact logs/exports.
- **Public or shareable:** school public information only when explicitly authorized; public-campus co-location does not make student data public.

#### 8.3 Immutable records versus legal deletion

Propose append-only operational protections (DB grant separation, API deny-write, tamper-evident hashes/periodic checks if justified, backup controls). A deletion, correction or withdrawal request concerning personal data must be evaluated under verified legal retention and recordkeeping obligations. **Do not equate “append-only” with “retain every identifying field forever.”** Design pseudonymization/separation of personal identifiers without silently destroying legally required student/fee history.

#### 8.4 Authentication details still open

Choose security-reviewed session storage, idle/absolute timeouts, Secure/HttpOnly/SameSite cookie settings, CSRF strategy for state-changing endpoints, MFA enrollment/recovery and step-up authentication, session revocation after role changes, credential hashing if self-hosted, rate limiting and support-access break-glass policy. Central login and privileged MFA are *approved requirements*; specific provider and algorithms are not.

---

### 9. Policy precedence, workflow approvals and job delivery

#### 9.1 Deterministic policy resolution (proposed)

1. Compute legal applicability (jurisdiction, governing board, school type, effective date) from verified requirements.
2. Enforce non-overridable statutory and platform-security restrictions.
3. Resolve valid, approved school-specific policy over an organization/default policy where override is permitted.
4. Apply appropriate academic-year/effective-time scope **using a documented precedence table**; don't improvise tie-breaks.
5. Reject or escalate overlapping policies at the same priority with incompatible values rather than silently selecting the most recently edited.
6. Record published policy version(s), input digest and result for any consequential action.

**OPEN:** merging vs replacing policy settings, inheritance of concession caps, school/year specificity, multiple concurrent concessions and regulatory effective-date boundaries. Don't issue dependent fee-policy migrations until specified.

#### 9.2 Shared approvals

Every request has a tenant, optional school scope, requesting actor, subject linkage, requested operation, reason and applicable policy version. Steps define authorities and escalation. Approver permissions are checked *at decision time*; workflow continuation revalidates current subject state. Two devices cannot independently approve one pending step to duplicate an effect. Denied requests preserve history. Sensitive exceptions require mandatory remarks. A trustee does not override statutory constraints.

#### 9.3 Reliable jobs and outbox

Durable `domain_event` emitted within the relevant business transaction where feasible → `automation_job` scheduled → Python worker leases/claims → checks tenant/school and current state → performs idempotent action → records `job_attempt` and outcome. Crashes/retries use the same stable business idempotency key; bounded backoff and terminal failures appear in authorized Operations Inbox. Recurring schedules generate distinct occurrence keys. External email/SMS/WhatsApp delivery may be at least once or uncertain; use deduplication and reconciliation, **never promise exact-once external delivery**. Do not activate providers before F04 authorization.

---

### 10. Migration sequencing — design only, no execution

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

#### 10.1 Pre-migration acceptance gates

- Product Owner has accepted the relevant physical schema and transaction specs.
- Migration tool and MariaDB behavior tested in authorized local disposable database.
- Every FK/UNIQUE/INDEX matches selected collation, engine, nullability and lifecycle state.
- Privilege/isolation and concurrency tests documented; CI migration checks available.
- Backup/restore and migration rehearsal plan approved before touching valuable environments.
- Existing repository and Git restrictions obeyed; no agent stages/commits/pushes without explicit permission.

---

### 11. Verification matrix for a future authorized implementation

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

### 12. Unresolved gates and recommended disposition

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

#### 12.1 Decisions this specification deliberately does **not** invent

No universal GR register practice, no fixed legal data-retention period, no mandated fee penalty amount, no final permission matrix, no final payment or messaging gateway, no hosting vendor, no automatic legal consent assumption, no exact database migration tool, no fixed policy merge semantics, no guaranteed gap-free sequences or exactly-once external delivery, and no production schema authorization.

---

### 13. Traceability to approved architecture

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

### 14. Single-document delivery acceptance checklist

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

### 15. Independent-review disposition and Checkpoint 004-F alignment

**Document status remains PROPOSED; no physical MariaDB schema or migration authorized.** Binding business decisions: 004-F-01 through 004-F-08. Earlier 94 approved decisions preserved. This section defines requirements for the next *technical* specification and does not silently approve its suggested columns.

#### M1A corrections required before physical DDL

| Topic | Binding invariant | Proposed design candidate / unresolved engineering choice |
|---|---|---|
| Platform operator and support grant | Platform administration is separate; exceptional school-data access authorized, expiring, reasoned, audited and customer-visible (004-F-02) | **Recommended:** Separate `platform_operator` / `platform_role_assignment` + `support_access_grant` (customer-authorized, scoped, expiring, revocable); credential-free CLI/token bootstrap (pending PO acceptance). |
| Role scope | Release 1 `TENANT`/`SCHOOL` only (004-F-01); NULL school never grants authority by itself | **Recommended:** `role_assignment.scope_type` (`TENANT` \| `SCHOOL`) with `CHECK` consistency; repeat school rows; `role_permission` only (no `is_super_admin` bypass); ceiling & last-admin guards (pending PO acceptance). |
| Platform audit | Platform-wide events cannot inherit `organization_id NOT NULL` from the `TENANT` template | **Recommended (Option A):** Separate `platform_audit_event` / `platform_security_event` from tenant `audit_event` / `security_event` (`organization_id NOT NULL`); `app` DB role `INSERT`/`SELECT` only (pending PO acceptance). |
| Isolation | Every read/write/job/file checked by explicit authorized tenant and school context; tenant-safe FK relationships prevent cross-tenant writes | **Recommended:** Composite keys `(organization_id, id)` / `(organization_id, school_id, id)` + mandatory server-side `AuthContext` in repositories; fail closed (verify on MariaDB 11.8.10). |
| Database baseline | Migrations are controlled, repeatable and tested | **Recommended (`G11`):** SQLAlchemy 2.x + Alembic + PyMySQL (sync initially) on Python 3.13 / MariaDB 11.8; `BIGINT UNSIGNED` PKs, `DATETIME(6)` UTC, `utf8mb4_unicode_ci`, separate `migrator` vs `app` DB roles (pending PO acceptance & MariaDB verification). |
| CI / API | Migrations must be tested; frontend/backend contracts consistent | **Recommended:** `/api/v1` OpenAPI 3.1 contract, standard error/pagination/idempotency envelope; future CI update to trigger on `database/` and run MariaDB 11.8 integration tests (CI YAML untouched now). |

#### Later-milestone correctness gates

- **Admissions:** Store typed core applicant details and validated versioned configurable fields before canonical student confirmation. Preliminary duplicate screening before confirmation-dependent payment; concurrency-safe finalization. A candidate pre-admission fee account/identity must support legally configurable refund or retention without rewriting existing postings. Parent-submitted applications remain OUT OF SCOPE (004-F-03/04).
- **Students:** Tenant-wide internal identity with masked cross-school matching and authorized record linking (004-F-05); optional campus placement with dated school-campus validation (004-F-07). Imported GRs occupy the same uniqueness namespace as generated numbers; stable series must not reset when display formats change.
- **Student finance:** An authoritative ledger must distinguish receivable outstanding from unapplied verified collections. A single `amount_signed` cannot be assumed to encode both effects; separate delta columns or sub-ledgers are candidates only. Final posting matrix (including pre-admission collections, advance funds, refunds, reversal, bounced instrument, penalties, opening balances) remains **BLOCKED-FIN**. No fee/ledger/receipt migration until accepted. Cumulative concession authority is approved (004-F-08); exact stacking rules remain open.
- **Approvals/jobs:** Immutable approved proposal and subject version; Trustee/Super Admin escalation with action-specific fallback (004-F-06); non-approval exception work items; lease owner/fencing/idempotent outcome and provider reconciliation before first relevant worker.
- **Policies/UX:** School-configured typed form/control schema, explainable policy preview and deterministic precedence; no unbounded JSON scripting. School/class/department permission expansion deferred.

#### Remaining open gates (not inadvertently approved)

G01 readmission/GR legal checks; G02/G08/G16 signed posting/refund/rounding/fee stacking; G03–G06 academic, campus and candidate matching mechanics; G07 policy precedence; G09 auth/session and bootstrap; G10 job leasing/retries; G11 DB stack; G12/G13 production/provider/legal; G15 physical tenant FK strategy. Preserve OPEN markers in earlier sections until formally closed.

**Note on the earlier candidate table rows:** Any existing row suggesting unrestricted NULL role scope, a required student FK on *pre-admission* money, a universal single-delta finance ledger, or platform events with a compulsory tenant key is superseded by the guards above. Those rows must not be copied verbatim into migration code.

### 16. As built for M1A: audit, delegation and emergency suspension (migration `0004`, 7 December 2026)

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

### 17. As built for M1A closure (migration `0005`, 8 December 2026)

| Table or change | Holds | Key integrity rules |
|---|---|---|
| `suspension_review` | One independent decision: `CONTINUE` or `RELEASE`, reason, time | Reviewer differs from suspender (`CHECK` with composite FK); no update or delete by application accounts |
| `recovery_case` | Request and decision to recover a sole administrator | Decider differs from requester and suspender; identity fixed at `NOT_VERIFIED`; one open case per suspension and organization; unique case reference |
| `emergency_suspension` | Adds `review_due_at`, `release_review_id` | Deadline at most 24 hours after creation; a release points to the releaser's own review |
| `notification_obligation` | Adds `recovery_case_id` and recovery event types | Unique per organization, suspension, event and case |

---

## Part III — Milestone 1 Readiness Review (preserved source)

## School Management ERP — Milestone 1 Database Implementation Readiness Review

**Document ID:** SCHOOL-ERP-CP004-M1-READINESS-R1
**Date:** 7 December 2026
**Status:** **REVIEW COMPLETE — CONDITIONAL / NOT AUTHORIZED FOR IMPLEMENTATION**

> **Superseded in part (AUTH-SEC-004, 9 December 2026):** every reference below to privileged MFA, authenticator-app/TOTP, MFA enrollment/recovery/step-up, `mfa_factor` or `mfa_challenge` is **superseded and removed**. Approved authentication is username/password, mobile OTP and email OTP with fresh reauthentication (password or a one-time code to the account's own verified email/mobile). Text below is kept as the historical record of the design at its date. See `docs/ARCHITECTURE-DECISIONS.md` (AUTH-SEC-004) and `docs/FOUNDATION-API-REFERENCE.md` (Part I; formerly `docs/AUTH-API-HANDOVER.md`).
**Scope:** Minimum Organization, School, Campus, Membership, Role and Access-Control foundation
**Basis inspected:** `SCHOOL-ERP-CP004-ENTITY-DICTIONARY-AND-RELATIONSHIP-MATRIX.md` (the 74-candidate detailed design); `SCHOOL-ERP-CP004-LOGICAL-DATABASE-BLUEPRINT.md`; approved Checkpoints 003 and 004 as represented in the supplied project documentation.
**Authority:** The 21 Checkpoint 004 decisions and earlier Checkpoint 003 requirements remain approved. All physical schema choices in this document are **recommendations**, not newly approved decisions.
**Execution restriction:** No DDL, migrations, application code, database commands, Git writes or deployments are authorized by this review.

---

### 1. Review verdict

**The existing entity dictionary is sufficiently comprehensive to serve as the design baseline. It should not be rewritten or expanded into all 74 database tables before the first implementation milestone.**

The first milestone can be divided into (a) tenant/school/campus and basic authorization data relationships, and (b) secure authentication, invitation and privileged-access behavior. The latter has unresolved security choices and **must not be implemented from guesses**.

| Area | Verdict | Reason |
|---|---|---|
| Approved Checkpoint 004 directions | **PASS** | Shared MariaDB, tenant separation, many-to-many campus association, scoped roles and centralized authentication are represented. |
| Initial institution relationship model | **CONDITIONALLY READY** | Logical entities are clear; final composite FK, interval and code-uniqueness implementation needs specification and MariaDB verification. |
| Role/membership model | **CONDITIONALLY READY** | Need an authoritative meaning for tenant-wide assignments and explicit school-scoped grants; avoid implicit rights from nullable fields. |
| Authentication and invitation model | **BLOCKED FOR IMPLEMENTATION** | Identity/credential strategy, MFA, session/cookie/CSRF security and privileged bootstrap are not finalized (G09). |
| Migration framework | **BLOCKED FOR IMPLEMENTATION** | ORM/database access and migration-tool choice is unresolved (G11). |
| Fees, GR and admissions tables | **NOT PART OF MILESTONE 1** | Their G01/G02/G06/G07/G16 decisions should be resolved before their respective milestones, not used to prevent planning the foundation. |
| Production readiness | **NOT IN SCOPE** | Hosting, backup, legal and provider decisions remain separate gates. |

**Result:** Approve *planning and detailed specification* of the minimum foundation; **do not authorize migrations or login implementation yet**.

### 2. Review findings that should be addressed in the existing specifications

These are precise review observations, not reasons to discard the original document.

1. **Migration sequencing references unresolved dependencies.** The original specification lists M01 (institution), M02 (academics), M03 (identity), but the intended first user journey depends on controlled memberships/roles. For milestone planning, build the institution and authorization foundations together, while deferring academic structure unless needed for early school configuration.
2. **School context cannot be inferred from membership alone.** A valid `organization_membership` gives no school permission; an explicit, effective and authorized role assignment must grant actions for each school.
3. **Tenant-wide role ambiguity must be eliminated.** `role_assignment.school_id = NULL` may represent a trust-wide grant *only when the role and assignment expressly authorize tenant scope*. It must never mean unrestricted access by default.
4. **Shared campuses are not a permission bridge.** Every `school_campus_assignment` must validate both referenced rows belong to the same tenant. Its existence grants no user permission to another school.
5. **Global account identity needs separate security rules.** `user_account` may be global, but a user must never acquire a tenant's data simply by knowing a school ID, email address or invitation URL. Invitation consumption must validate issuer rights and intended scope.
6. **Historical assignments require clear interval semantics.** Adopt one documented half-open timestamp/date interval convention if approved, avoid duplicate simultaneous active assignments, and preserve historical records. MariaDB uniqueness indexes alone will not enforce arbitrary overlapping ranges.
7. **Composite FK feasibility must be tested.** Candidate keys such as `(organization_id, id)` for schools/campuses and `(organization_id, school_id, id)` for school-scoped children need real MariaDB 11.8 test validation before final DDL. Global IDs alone do not guard against mismatched tenant relationships.
8. **The relationship-matrix Markdown should be checked.** In the uploaded entity dictionary, Section 4 shows a blank line between the Markdown table's header separator and its first body row. That can break rendering in strict Markdown parsers. This is a formatting correction for the existing source, not a business-design change.
9. **The detailed design's candidate 74 tables are not the implementation minimum.** Do not create admission, fee, notification, GR, document and automation tables merely to complete the list. Preserve their planned relationships as later migrations.
10. **Auth, security audit and role versions must have one authoritative model.** Avoid introducing both a generic free-form permission system and separate hardcoded grants that disagree. The immutable permission catalog is code-defined; customer configuration assigns supported permissions, not executable privileges.

### 3. Proposed Milestone 1 scope — a smaller, testable foundation

#### 3.1 Slice M1A: Organization, schools, campuses and authorization structure

| Proposed candidate table | Why needed | Minimal relationships | Status |
|---|---|---|---|
| `organization` | Stable tenant owner | Top-level tenant ID | Candidate for M1A |
| `school` | School-specific operational scope | FK to organization | Candidate for M1A |
| `campus` | Distinct physical location | FK to organization | Candidate for M1A |
| `school_campus_assignment` | Many-to-many school/campus with history | FK to school and campus, same tenant | Candidate for M1A |
| `user_account` | Stable login-capable identity anchor | Global ID; no implicit tenant access | Candidate for M1A; credential operations remain blocked |
| `organization_membership` | Explicit user-to-tenant association | Organization and account FKs | Candidate for M1A |
| `permission` | Stable catalog of known product actions | Global code; do not allow arbitrary user scripts | Candidate for M1A |
| `role` | Institution-controlled permission group | FK to organization | Candidate for M1A |
| `role_permission` | Grant supported permissions to role | Role and catalog FK; same tenant | Candidate for M1A |
| `role_assignment` | Actual time/scope-limited authority | Membership, role, optionally explicit school | Candidate for M1A |
| `audit_event` | Sensitive changes and authorization trace | Actor/service, tenant/school and action references | Design first; implementation coupling and append-only protection must be specified |

**Planning count:** 11 candidate tables (not an approved count, and not an instruction to create them). The actual physical model may consolidate or split entities where justified. Do not introduce a separate `school_access_assignment` unless the role assignment model demonstrably cannot represent multiple assigned schools; repeating one scoped assignment per school is a viable candidate.

#### 3.2 Slice M1B: Secure account operation and administrative onboarding

| Proposed candidate table | Why needed | Dependency |
|---|---|---|
| `user_invitation` | Controlled, expiring institution invitations | Inviter rights, role/scope verification, single-use token design |
| `auth_session` | Central server-managed login/session | Security-reviewed auth strategy, cookie and CSRF contract |
| `mfa_factor` | Privileged MFA | Factor choice, enrollment, recovery, encryption/key custody |
| `security_event` | Authentication/denial/security reporting | Visibility boundaries for platform vs tenant and data minimization |

**Planning count:** 4 additional candidates. These are **not approved for implementation** until G09 is resolved. Additional tables for MFA challenges or recovery may become necessary after the authentication threat-model review.

#### 3.3 Not in Milestone 1

Defer actual `student`, `guardian`, admission, GR, numbering registries, academic enrollments, fee obligations, fee ledger, payment, refunds, policy/approval engine, background jobs, notification, document storage and reporting implementations. They remain approved as *product capabilities*, but their schema must be designed and released in dependent milestones.

Academic `academic_year`, `academic_level`, `class_unit`, `section_unit` are also deferred from the **minimum access-control foundation** unless the approved first milestone specifically includes setup screens for academic configuration; their relationships should still be planned, not built prematurely.

### 4. Proposed minimum relationships and integrity rules

| Parent | Child | Relationship | Mandatory safeguard |
|---|---|---|---|
| `organization` | `school` | 1:N | Every school has exactly one tenant owner in initial model. |
| `organization` | `campus` | 1:N | Every campus belongs to a tenant; identical physical addresses in different tenants are not shared data. |
| `school` + `campus` | `school_campus_assignment` | M:N via dated row | Tenant keys must match both parents; no overlapping duplicate active pair. |
| `user_account` | `organization_membership` | 1:N | Membership must be active; account alone has no tenant authority. |
| `organization` | `organization_membership` | 1:N | At most one effective active membership per user and tenant, unless historic versioning explicitly permits otherwise. |
| `organization` | `role` | 1:N | Tenant-specific role catalog; platform permission guardrails are not editable. |
| `role` + `permission` | `role_permission` | M:N via grant row | Role belongs to same tenant as grant; permissions come from known product catalog. |
| `organization_membership` + `role` | `role_assignment` | M:N via dated assignment | Membership and role same tenant; effective scope and permission checks on every operation. |
| `school` | `role_assignment` | 0..N school-scoped assignments | Any referenced school same tenant as membership and role; null school does not imply universal access. |
| `organization` | `audit_event` | 1:N for tenant event | Append-only controlled writes; restricted reads; platform events handled separately. |

#### Suggested database keys for design review (NOT executable DDL)

- `organization.id` and other internal IDs: stable surrogate keys, not visible GR/admission numbers.
- `school`: unique tenant+school-code candidate and alternative referenced candidate key `(organization_id, id)`.
- `campus`: optional tenant+campus-code uniqueness and alternative key `(organization_id, id)`.
- `school_campus_assignment`: index `(organization_id, school_id, campus_id, starts_on)`; overlap guard through transactional validation/locking or another tested mechanism.
- `organization_membership`: organization+user lookup; choose explicit history and active-membership uniqueness strategy.
- `role`: tenant+role-code uniqueness; preserve role history when renaming.
- `role_permission`: unique tenant+role+permission combination, subject to effective-version design.
- `role_assignment`: lookups for membership, school and effective period; unique/overlap rule requires written policy.
- `audit_event`: immutable event ID, correlation ID, actor, scope, occurred time and constrained visibility.

**Do not interpret uniqueness of a global surrogate ID as sufficient cross-tenant protection.** Authorization must check the selected tenant, school and action and structural relationships must reject mismatched references.

### 5. Security and access acceptance examples

Every one of the following must be demonstrable in a future authorized implementation:

| Test | Expected result |
|---|---|
| Tenant A admin requests Tenant B school by guessed ID | Denied without data disclosure; sensitive denial audit. |
| Principal assigned only School A requests School B student or configuration | Denied even when both schools belong to same trust. |
| Trustee explicitly assigned tenant-wide Super Admin | May administer permitted schools within their tenant only. |
| Principal assigned two specific schools | Can exercise permitted actions in both, but not a third school. |
| Two schools share one campus | No student, financial or permission sharing is implied. |
| Invalid tenant/school combination in a campus assignment | Structurally rejected; never silently linked. |
| Revoked membership or role grant | Subsequent operations denied; affected sessions evaluated for revocation. |
| Attempted self-grant of Super Admin authority | Rejected unless an independently authorized elevation flow explicitly permits it. |
| Modified or replayed invitation token | Rejected; no unauthorized school grants. |
| Concurrent duplicate campus assignments | At most one intended active association; history preserved. |
| Historical role reassignment | Previous authority remains auditable; effective-current rights evaluated on each request. |
| Platform operator requests student records without authorized support procedure | Denied; platform administration is not an automatic tenant-data bypass. |

### 6. Actual blockers before authorizing Milestone 1 implementation

#### Must resolve before the FIRST migration

**G11 — Database library and migration framework.** Select the Python/MariaDB DB access approach and versioned migration tool; verify MariaDB 11.8 compatibility; demonstrate idempotent upgrade, failed migration handling, backup/recovery expectations and local disposable-database rehearsal. This is a consequential technical-design approval, not an invitation for agents to pick arbitrarily.

**G15 (relevant subset) — Tenant-safe relationship enforcement.** For the M1 tables, choose and test composite foreign-key construction or an equivalent *demonstrably enforceable* strategy. Generic polymorphic document/approval subject links can remain deferred because they are not part of M1.

**M1-specific permission-scope clarification.** Decide whether role assignments are repeated per school, and how a tenant-wide assignment is explicitly represented. Recommend repeated school-scoped assignments plus an explicit `scope_type`/separate tenant-wide authorization indicator; never use `school_id=NULL` alone as a grant.

**M1-specific bootstrap clarification.** Define the authorized first platform administrator and initial customer trustee invitation path, with no default passwords or unrestricted secret backdoor. Approve a safe bootstrap process before account provisioning.

#### Must resolve before LOGIN / INVITATION / MFA implementation

**G09 — Authentication security model.** Choose session and credential implementation, MFA factor(s), enrollment/recovery, HTTPS cookie settings, CSRF protection, password-reset strategy if used, privilege-change session invalidation, rate limiting, user-account uniqueness normalization, and separation of platform versus tenant identities. Obtain architecture/security approval.

#### Can wait until later milestones

- G01: legally valid General Register linkage/readmission semantics.
- G02/G16: fee ledger posting, unapplied funds and receipt grouping.
- G03: overlapping enrollment and dual-school cases.
- G04/G05: campus-at-enrollment and final academic hierarchy shape (unless academic setup is pulled into M1).
- G06: admission duplicate/canonical-student workflow.
- G07/G08: complete policy precedence and money/late-fee details.
- G10: durable worker leasing and notification semantics.
- G12/G13: production vendors, legal retention and live-student processing (must close before live use).
- G14: cross-school fee settlement policy.

**Important:** Deferring a gate means it does not block **the M1 foundation**; it still blocks its own dependent implementation or real-data release.

### 7. Proposed sequence after this review

1. **Accept this review as a technical planning baseline.** Do not mistake the proposed table slice for approved DDL.
2. **Make the four foundational technical choices:** migration tool (G11), tenant-safe FKs (M1 subset G15), role scope semantics, and secure tenant bootstrap. Include G09 before login work.
3. **Specify M1 schema and API acceptance as a narrowly scoped implementation ticket** referencing existing governing documents and this review; no 74-table migration.
4. **Product Owner authorizes Claude explicitly** to create only the approved local schema/migrations and tests, with no Git writes unless separately authorized.
5. **Run tenant isolation, FK integrity, concurrency and migration/recovery tests in the authorized local environment.** Keep synthetic-only data.
6. **Antigravity builds approved setup/frontend screens against agreed API contracts**, only when the respective endpoints and authorization requirements are defined.
7. Return verification evidence to the Product Owner before expanding to Admissions/GR and finance migrations.

### 8. Definition of Ready for the first backend ticket

A future first implementation ticket is **READY** only if all boxes are checked:

- [ ] Relevant tables and exact DDL constraints for the chosen M1 slice have been reviewed and approved.
- [ ] G11 migration/library choice and MariaDB compatibility verification are complete.
- [ ] Tenant-safe parent/child FK strategy selected and tested on a disposable local database.
- [ ] Role assignment school vs tenant-wide scope rules are explicit.
- [ ] Initial authorized bootstrap/invitation design is explicit.
- [ ] If login is in scope, G09 credentials/session/MFA/CSRF decisions and threat model are approved.
- [ ] Every operation has a documented default-deny tenant/school permission check.
- [ ] The ticket explicitly prohibits touching Admissions, GR, Fees and automation schema.
- [ ] Local DB backup/recovery expectations and migration test plan are documented.
- [ ] A Product Owner implementation authorization exists; Git writes require their own approval.

### 9. Final review disposition

**Approved product/architecture directions preserved:** Checkpoint 003 and all 21 Checkpoint 004 decisions.
**Existing 74-candidate entity dictionary:** Keep as proposed reference; no blanket implementation approval.
**Recommended initial scope:** 11 M1A candidates plus up to 4 M1B candidates following security design; not 74 tables.
**Current implementation readiness:** **NOT READY**, pending the short list of foundational technical decisions above.
**Next activity:** Review and approve the minimum Milestone 1 physical design decisions, then issue a strictly scoped Claude implementation prompt.
**Actions taken in preparing this document:** Offline review and new Markdown deliverable only. No local application repository, MariaDB server, Git history or hosted environment has been modified.

---

### 10. Post-independent-review M1A/M1B gate alignment (Checkpoint 004-F)

**Approved product choices:** 004-F-01–004-F-08; 102 total approved decisions across the register. This document is an implementation *readiness assessment*, not authorization for code, schema, Git or CI edits. The earlier M1A 11-table/M1B 4-table counts remain indicative, not fixed requirements.

#### Must resolve **before M1A DDL** (Recommended Technical Baseline — Pending PO Acceptance)
1. **Database access & migrations (`G11`):** Recommended: **SQLAlchemy 2.x + Alembic + PyMySQL** (initially synchronous) on Python 3.13 / MariaDB 11.8.10; `BIGINT UNSIGNED` surrogate PKs, `DATETIME(6)` UTC, `utf8mb4_unicode_ci`, service-owned transactions, separate `migrator` (DDL) vs `app` (DML) DB privileges, and forward-fix + backup recovery. Must be verified against local Docker MariaDB 11.8.10.
2. **Roles & scope (`004-F-01`):** Recommended: single `role_assignment` with `scope_type` (`TENANT` | `SCHOOL`) + `CHECK` constraint, `role_permission` as sole permission source (no `is_super_admin` bypass), assigner delegation ceilings, no self-elevation, and last-active-Super-Admin protection.
3. **Platform Owner, support & bootstrap (`004-F-02`):** Recommended: separate `platform_operator` / `platform_role_assignment` (zero default tenant access), `support_access_grant` (customer-authorized, scoped, reasoned, expiring, revocable, audited), and credential-free CLI/single-use token bootstrap.
4. **Platform vs tenant audit (`004-B-04`):** Recommended **Option A**: separate `platform_audit_event` / `platform_security_event` from tenant `audit_event` / `security_event` (`organization_id NOT NULL`); `app` DB role restricted to `INSERT`/`SELECT` on audit tables; consequential mutations roll back if audit write fails.
5. **Tenant-safe isolation (`G15` M1A subset):** Recommended: composite keys `(organization_id, id)` and `(organization_id, school_id, id)` in MariaDB + mandatory server-side `AuthContext` in repositories (fail closed when missing). Verify composite FK behavior on MariaDB 11.8.10.
6. **Minimum API conventions (`004-E-01`):** Recommended: `/api/v1` OpenAPI 3.1 contract, explicit server-validated org/school context, standard error envelope (`400`/`422`, `401`, `403`, `404`, `409`), bounded `limit`/`offset` pagination, `Idempotency-Key` on retryable mutations, and ISO-8601 UTC timestamps.

#### Must resolve **before M1B auth/UI**
Secure global account/invite linking consent, authentication reset and MFA recovery, trustee/admin step-up enforcement, CSRF/cookie topology, tenant context switching and session revocation (`G09`). Prevent cross-user/tenant caching and prefetch leakage in authenticated Next.js pages; test with two tenants and changing roles.

#### Milestone 1A Acceptance Contract (Future Implementation Gate — Do Not Execute Now)
- **Database & migrations:** Clean install and repeated Alembic execution succeed on MariaDB 11.8.10; `migrator` vs `app` DB privileges verified; failure/recovery rehearsal documented.
- **Tenant isolation:** Cross-tenant FKs rejected by MariaDB; unauthorized cross-school queries denied; missing `AuthContext` fails closed; negative isolation tests pass.
- **Roles & platform safety:** School-scoped roles cannot become tenant-wide; self-elevation and above-ceiling grants denied; last-active-Super-Admin protected; platform identities have zero default tenant access; support grants enforce scope and expiry.
- **Audit & engineering:** Platform and tenant audits isolated; `app` DB role cannot `UPDATE`/`DELETE` audit rows; `pytest` + MariaDB integration tests pass; CI covers `backend/` and `database/` with MariaDB 11.8; zero unauthorized Git writes.

#### Deferred without blocking M1A
Staff-operated Admissions (004-F-03), lawful school-configurable application-fee disposition (004-F-04), masked cross-school student linking (004-F-05), action-specific approval fallback (004-F-06), optional campus placement (004-F-07) and cumulative concessions (004-F-08) must be honored before their respective modules. No approval of physical finance tables or payment provider is implied.

### 11. M1A qualification evidence (Foundation 2C, 7 December 2026)

The §10 acceptance contract, checked locally on MariaDB 11.8.10: clean and repeated migration; separate migrator, application and authority accounts; cross-tenant and cross-school denial; ceiling, self-elevation and last-administrator guards; support scope and expiry; tenant and platform audit kept apart and append-only to application accounts; backup, restore and restart. Decisions: `M1A-PO-01`–`05` in the architecture register.

Not covered: hosted CI (needs Git authorization), the `database/` trigger path (no such directory; migrations are in `backend/`), HTTP exposure (none exists), and anything in M1B. This is not Product Owner acceptance of M1A and not production readiness.

### 12. M1A closure and M1B-01 handover (8 December 2026)

`M1A-CLOSE-01`–`04` are implemented locally to the limits stated in the architecture register (migration `0005`). Sole-administrator recovery is a recorded foundation, **not** a working end-to-end journey. Hosted CI and Product Owner acceptance are outstanding.

**Proposed first slice, M1B-01 Secure Authentication Core:** verified identity, invitation and activation, password or approved identity provider, sessions, a server-built actor context, membership check, login/logout and their security tests.

**Needed before it starts (the open parts of G09; approved decisions such as 004-B-03 are not reopened):**

1. Credential method: password or identity provider, and the library or provider.
2. Session store, lifetimes and revocation, and the browser/API topology that fixes cookie settings and CSRF design.
3. How an invitation reaches a person before notification delivery exists (a verified channel, or an administrator-conveyed single-use link).
4. Email verification at activation: only a *verified* `login_email` is unique today, so unverified duplicates can exist and activation needs a rule for them.
5. How platform operators sign in and prove who they are, kept separate from tenant users.
6. Which database credential each part of the API process uses (`app` or `authority`).

Privileged MFA is approved (004-B-03) and follows in a later slice; privileged accounts must not be used with real data before it exists.
