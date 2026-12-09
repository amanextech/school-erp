# School Management ERP — Logical MariaDB Database Blueprint

**Document ID:** SCHOOL-ERP-CP004-DATA-MODEL-R2
**Checkpoint:** 004 — Technical Design / Logical Data Model
**Date:** 7 December 2026
**Status:** **INDEPENDENTLY REVIEWED LOGICAL DESIGN — PROPOSED, PENDING OWNER ACCEPTANCE**
**Scope:** Release 1 — Admissions, Student Management, Student Fee Management and essential shared capabilities
**Environment:** Shared MariaDB 11.8 development baseline; Python/FastAPI backend; Next.js frontend
**Source of truth for approved decisions:** `docs/ARCHITECTURE-DECISIONS.md`, `docs/PRODUCT-SCOPE.md`, `docs/AUTOMATION-PRINCIPLES.md`, `docs/IMPLEMENTATION-ROADMAP.md`
**Restrictions:** This file is a design deliverable. **No SQL DDL, migrations, Docker/database modification, application implementation, deployment, or Git operations are authorized.**

---

## 1. Executive summary

**R2 review note (7 December 2026):** This revision preserves the approved Checkpoint 003/004 requirements and corrects or clarifies proposed logical modeling around admission confirmation, register entry continuity, tenant-safe relationships, money/ledger posting, refunds, and policy/automation state. The revised *logical model is not a physical schema approval*. See Section 14 for the reviewed findings and remaining decisions.

This document turns the **21 approved Checkpoint 004 architecture decisions** and the earlier Checkpoint 003 requirements into a proposed **conceptual and logical relational model**. It intentionally does **not** claim that the exact tables, identifiers, constraints, libraries, indexes, or transaction algorithms are already approved. Those details must be reviewed before generating physical MariaDB schema.

### Approved invariants (must not be changed by technical implementation)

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

### Reading conventions

- **APPROVED:** Already authorized business or architecture constraint.
- **PROPOSED:** This document's recommended way to represent that constraint; **not yet authorized as a physical table**.
- **OPEN:** Requires technical design choice, external legal verification or Product Owner decision.
- Logical entity names use `snake_case` for clarity, **not final database naming**. A field tagged **PK** is an internal surrogate key; **FK** is a relationship candidate.
- All proposed tenant-owned entities have an `organization_id` or must be accessible only through a guaranteed tenant-scoped parent relationship. Where explicit `organization_id` is recommended on a child, the database and service layer must validate consistency; simply adding the column does not secure data.
- `school_id` means the authoritative school scope where applicable; a school reference never broadens a user's permissions.
- Dates are illustrative. Effective dates / intervals are logical concepts; exact inclusive/exclusive range convention is **OPEN**.

---

## 2. Logical domains and their relationships

| Domain | Primary responsibility | Representative logical entities | Primary approval references |
|---|---|---|---|
| Institution | Tenant, schools, campuses, academic hierarchy | `organization`, `school`, `campus`, `school_campus_assignment`, `academic_year`, `academic_level`, `class`, `section` | 003-A, 004-A-01/02/04 |
| Identity and access | Authentication, membership, rights, permission scopes | `user_account`, `organization_membership`, `role`, `permission`, `role_permission`, `role_assignment`, `session`, `mfa_factor` | 003-B, 004-B-01/02/03 |
| Admissions and students | Applications, students, school entry/exit, GR, enrollment history | `student`, `guardian`, `student_guardian`, `admission_application`, `admission_exam`, `school_admission`, `general_register_entry`, `academic_enrollment`, `withdrawal` | 003-C-ADM/STU, 004-A-03/04/05 |
| Student fees | Policies, assessed obligations, collections, allocation, reconciliation | `fee_head`, `fee_structure_version`, `student_fee_obligation`, `payment`, `payment_allocation`, `fee_ledger_entry`, `receipt`, `financial_adjustment`, `refund` | 003-C-FEE, 004-C-01/02/03/04 |
| Policies and operations | Configurable business rules, approvals, background automation, communications | `policy_definition`, `policy_version`, `approval_request`, `approval_decision`, `domain_event`, `automation_job`, `notification_delivery`, `scheduled_report` | 003-D, 004-D-01/02/03/04 |
| Governance and files | Secure documents, audits, imports, migration tracing | `document_record`, `document_link`, `audit_event`, `import_batch`, `import_row_result` | 003-E/F, 004-B-04, 004-E-02/03/04 |

**Important:** Domains are groupings **within one database**, not independent databases or independent security perimeters. Application-level naming may differ from these candidate logical entities.

### 2.1 High-level conceptual relationship map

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

## 3. Tenant, school, campus and academic hierarchy

### 3.1 Entity catalogue — institution domain (PROPOSED)

| Entity | Logical purpose | Key fields / references (proposed) | Critical constraints |
|---|---|---|---|
| `organization` | Customer tenant, trust, society or standalone school owner | `id` PK, display/legal name, status, timezone, configuration | Stable tenant identity; never infer one tenant's scope from another tenant's school names |
| `school` | Independent administratively managed school | `id` PK, `organization_id` FK, school code, board affiliation(s), status | School belongs to exactly one tenant at a time in initial model; code uniqueness within tenant (proposed) |
| `campus` | Physical site / location | `id` PK, `organization_id` FK, campus name, address/location details, status | A campus can serve several schools **within that tenant**; physical co-location across different tenants never grants shared records |
| `school_campus_assignment` | Temporal many-to-many relation | `id` PK, `organization_id`, `school_id`, `campus_id`, valid-from/to, assignment status | Both school and campus must belong to same tenant; prevent conflicting duplicate active assignments; preserve changes |
| `academic_year` | School-defined calendar period | `id` PK, `organization_id`, `school_id`, name, start/end date, status | Year is school-scoped; overlapping academic periods policy **OPEN** |
| `academic_level` | School-configured hierarchy level (e.g., Primary) | `id` PK, school, label, order, effective dates, parent if applicable | **No hardcoded stage/class board mapping** |
| `class` | Configured school class/standard | `id` PK, school, academic structure association, display name/code, order, dates | School-controlled identity and label; preserve historical references |
| `section` | Configured division for a class | `id` PK, school, class, name/code, effective dates | Section must reference a compatible class and school |
| `academic_progression_rule` | School-defined standard next-year paths | `id`, school, relevant source/destination class, version/scope | Must allow approved exceptions for repeat, skip, section changes |

**Candidate extension (not mandatory separate tables):** academic streams, mediums of instruction, departments and board affiliation history. Preserve configurability in logical design even if physical modeling chooses a generalized academic-unit model. A generalized tree is **not automatically approved** merely because it seems flexible.

### 3.2 School/campus assignments

- A school may have **zero, one or several campus assignments** at configuration time, subject to activation validations decided later.
- A campus may host several schools; **school data never becomes campus data** merely because the physical address is shared.
- Assignment changes must not retroactively rewrite a student's campus location, a previously issued certificate or historical enrollment; historical snapshots/references may be needed.
- If the same property serves unrelated organizations, represent physical addresses independently unless cross-tenant shared-facility modeling receives separate authorization.
- **OPEN:** Whether enrollments/classes/sections and staff shifts must be tied to a campus in Release 1 or whether campus is only an organizational/location association. Avoid forcing every class to exactly one campus today.

### 3.3 Academic-history principles

- Academic structure records must have stable internal identifiers and editable displayed names.
- Historical enrollments retain school, academic year, class, section, status and effective dates.
- A rename must not change the meaning of an issued historical record. Consider display snapshots or version references in physical design.
- Avoid destructive cascading deletes of historically referenced schools, academic levels, classes or sections.

---

## 4. Users, access permissions and authentication

### 4.1 Logical identity and access entities (PROPOSED)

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

### 4.2 Authorization algorithm — mandatory properties

For every user/API/job/document/report/export operation:

1. Authenticate the actor or service identity; validate session and relevant MFA state.
2. Resolve *one explicitly selected organization context*; do not trust an arbitrary client-supplied `organization_id`.
3. Verify membership and tenant scope; select permitted school(s) for the requested resource.
4. Enforce the specific permission for the **action** (read/update/approve/refund/export/configure).
5. Verify object ownership (`organization_id`, and `school_id` when applicable) **inside the database access path**, not just in a page navigation check.
6. For cross-school trustee operations, ensure each included school's scope is authorized; no silent fan-out to other tenants.
7. Log sensitive successes and denials without exposing unnecessary student data.

**Recommended defense in depth:** scoped repositories/service methods, consistent policy dependencies in FastAPI, composite foreign-key strategies or tenant cross-checks, integration tests for direct-object-reference attacks, and explicit allowlisted actions for workers. MariaDB does not automatically provide PostgreSQL-style row-level security for this use case; the application must enforce isolation reliably.

### 4.3 Security decisions reserved for later

- Actual account identity provider, password-hashing strategy, session storage, rotation, CSRF strategy, MFA mechanism and recovery process.
- Exact permission catalog and separation-of-duties matrix, including whether a requester's higher privilege can ever allow same-actor approval (default: prohibit unauthorized self-approval).
- The minimum data access for AMANEX operational support; no general silent support access.

---

## 5. Students, guardians, admissions, GR and enrollment

### 5.1 Logical student and admission entities (PROPOSED)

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

### 5.2 Student identity is separate from all school records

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

### 5.3 Numbering model — integrity requirements

Use independent per-school numbering scheme families for at least:

| Number type | Associated entity | Example only | Scope / invariant |
|---|---|---|---|
| `ADMISSION` | `school_admission` | `ADM-2026-0042` | School-specific, generated automatically; not reused |
| `GR` | `general_register_entry` | `A/00051` | School register, persisted as text; not reused for a different student |
| `RECEIPT` | `receipt` | `REC-2026-0099` | School-specific, issued only under valid payment confirmation; never reused |

Recommended logical flow: validate configured format/version → lock the relevant sequence or use an equivalent atomic allocation strategy → reserve or allocate the next allowed number → record ownership and issuance state → commit required business changes atomically where feasible. A retry uses the same idempotency key/record rather than allocating a second number.

**Never:** `SELECT MAX(existing_number)+1` without concurrency protections; use GR text as a PK; reset a sequence casually on year change; recycle a number from an abandoned/voided issuance; overwrite an imported historical GR to conform to a new format.

**OPEN:** Legal GR reuse on readmission, allowance of original imported GRs with format exceptions, reservation expiry/void handling, permitted numbering gaps and exact year-reset policy. Avoid asserting gapless sequences; physical/business constraints may make that impractical.

### 5.4 Application and admission lifecycle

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

### 5.5 Academic enrollment constraints (PROPOSED)

- Every enrollment references a student and school admission consistent with its tenant/school.
- The referenced academic year, class and section belong to that school and an applicable time range.
- Do not overwrite older enrollment rows on promotion or transfer.
- Proposed uniqueness: prevent two identical active enrollments for the same student, school and academic year; exact exceptions for dual enrollment, repeat or school overlap are **OPEN**.
- Keep enrollment events and effective dates sufficient to reproduce a historical certificate/fee assessment.

---

## 6. Student fee ledger, obligations, payments and adjustments

### 6.1 Financial principle

**Approved:** The **student-fee transaction ledger** is the authoritative history. We are **not** introducing a full General Ledger. Each money-changing event must have an auditable immutable fact or a compensating transaction; editable balances must not become the source of truth.

### 6.2 Logical fee entities (PROPOSED)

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

### 6.3 Illustrative fee flow (not accounting journal specification)

1. School publishes fee rules for an academic year.
2. Student is assigned a fee structure, creating assessed installment **obligations** tied to the effective rule version.
3. A payment of ₹9,000 is recorded against ₹10,000 outstanding, then **verified**.
4. The allocation service applies ₹9,000 to eligible obligations according to school-configured priorities.
5. The student remains liable for ₹1,000. **No ₹1,000 concession was created.**
6. If an authorized person instead approves a ₹1,000 waiver/concession (10%), a distinct approved concession/adjustment entry reduces the obligation as permitted.
7. The ledger and balances reflect the actual events; no user overwrites the original ₹10,000 charge.

**Subtlety:** If the concession approval limit is 5% (₹500) on the obligation, a ₹1,000 requested concession must escalate to an appropriately authorized person **before posting**. The illustrative scenario is not a universal discount policy.

### 6.4 Ledger posting model (PROPOSED: requires detailed specification)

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

### 6.5 Required financial safety checks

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

## 7. Configurable policies, approvals and durable automation

### 7.1 Policy entities (PROPOSED)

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

### 7.2 Policy precedence (approved direction, detailed tie-breaks OPEN)

1. Determine the **applicability** of mandatory regulations by jurisdiction, board, institution type and effective date.
2. Apply non-overridable legal and platform-security guardrails.
3. Among permitted configurable policies, resolve an explicitly published, valid **school-specific** policy over a broader approved organization/default policy where the policy type allows an override.
4. Record the version(s) selected and evaluation outcome.
5. If two policies at the same precedence level conflict, do **not** silently choose the latest edit. Surface the conflict for resolution using a specified, testable rule.

**OPEN:** School/year specificity ordering, effective-time boundary, multiple eligible concessions, override merge vs replace semantics, and precedence across school-specific and tenant-wide approval matrices.

### 7.3 Shared approval workflow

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

### 7.4 Job processing and transaction delivery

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

## 8. Files, PDFs, imports and reporting

### 8.1 Private document representation (PROPOSED)

`document_record`: ID, organization, uploading actor/service, private storage key/reference, content type, size, integrity hash, purpose/type, original filename (safely handled), status, creation date, retention classification.

`document_link`: document ID, school scope if applicable, linked domain object type/key, relationship reason, authorization classification.

- Store **file bytes outside MariaDB**; only metadata and authorization references belong in MariaDB.
- Never expose unrestricted storage paths/URLs. Backend authorizes each upload, view, download and generated document request against tenant and school context.
- Treat generated receipts and LC/TC as issued historical artifacts, not replaceable live templates.
- Protect storage keys, scan/validate uploads as required, and preserve generated-document provenance.
- **OPEN:** production provider, encryption/key management, signed URL policy, retention, malware scanning approach, file-size limits and immutable storage options.

### 8.2 Import and migration provenance (PROPOSED)

`import_batch` contains organization, school, type (`STUDENT`, `GR`, `OPENING_BALANCE`, etc.), source checksum, initiating actor, mapping version, dry-run/approved/committed state, and counts.

`import_row_result` records row reference, candidate match, validation errors, accepted/rejected state and target ID/reference, avoiding unnecessary sensitive duplication.

- Preview before commit and preserve per-row errors.
- Authorized approval is required by applicable school policy.
- Preserve imported GR history, opening balances and migration lineage.
- A re-upload of the same batch must not create duplicate financial/opening balance effects or students.
- Real data must not be copied into the three-school synthetic demo.

### 8.3 Reports and derived views

- Trustee rollups may aggregate **permitted schools within the same tenant**.
- Principal reports are limited to assigned schools; data exports and scheduled emails follow the same authorization.
- Current balances may be calculated on demand or projected for performance; projections are **reconcilable with the authoritative ledger**.
- Report snapshots of sensitive data must retain access checks on retrieval, even after role changes.

---

## 9. Cross-tenant referential integrity and uniqueness

### 9.1 Tenant scoping rules

A student of tenant T cannot be linked to school, guardian, payment, admission, campus, enrollment or document belonging to tenant U.

**R2 integrity requirement:** Whenever a child stores both `organization_id` and `school_id` or a parent reference, the implementation must make *mismatched tenant/school combinations structurally impossible or transactionally rejected*. Authorization middleware alone is insufficient to prevent bad internal jobs or direct database writes. Proposed solutions (subject to schema review) include composite tenant-aware candidate keys/FKs, constrained write services and explicit transactional validation. Untrusted generic `object_type/object_id` links need an authorized reference registry or per-type validation contract.

For every school-scoped entity, ensure its school belongs to its `organization_id` and the parent references share that same scope.

**PROPOSED physical safeguards to evaluate later:** tenant-scoped composite foreign keys, scoped repository methods, foreign-key indexes, defensive triggers only if justified, and automated tests. A bare `organization_id` column **without referential consistency constraints** is not sufficient.

### 9.2 Logical uniqueness catalogue (PROPOSED, subject to exceptions)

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

### 9.3 Deletion and history

- Use explicit status/closure/supersession on referenced business entities rather than destructive deletion.
- Anonymization/erasure obligations require separate, legally verified policy; immutable history cannot be interpreted as an unconditional right to retain every personal attribute forever.
- Never `ON DELETE CASCADE` through financial, admissions, GR or audit chains without a carefully justified retention design.

---

## 10. Transaction boundaries and concurrency scenarios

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

## 11. Proposed API/data ownership boundaries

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

## 12. Testing and pilot acceptance matrix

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

## 13. Technical design deliverables before SQL implementation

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

## 14. Independent logical-design review and open questions (not yet approved)

### 14.1 Review findings and dispositions (R2)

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

### 14.2 Open technical and regulatory decisions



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

## 15. Traceability and ownership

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

### Review / approval state

- **Checkpoint 003 business architecture:** APPROVED; unchanged.
- **Checkpoint 004 decisions (21):** APPROVED; unchanged.
- **This logical entity catalogue, diagrams and suggested relationships:** **INDEPENDENTLY REVIEWED R2; PROPOSED, PENDING PRODUCT OWNER ACCEPTANCE**.
- **Physical MariaDB schema, migrations, FastAPI endpoints, application code, provider setup:** **NOT AUTHORIZED / NOT IMPLEMENTED BY THIS DOCUMENT**.
- **Next controlled gate:** Product Owner acceptance of reviewed R2 as the design baseline; resolve high-severity OPEN items and produce the entity dictionary, relationship matrix and financial posting matrix before authorizing affected physical SQL/schema implementation.

---

## 16. Post-review alignment — approved rules and unapproved technical responses

**Binding follow-up decisions:** 004-F-01–004-F-08 in `ARCHITECTURE-DECISIONS.md`. The 21 original Checkpoint 004 technical architecture decisions are preserved. This logical blueprint remains **proposed**, not physical DDL.

- **Platform/tenant access:** AMANEX support requires a time-limited, customer-visible, reasoned authorization. A platform identity has no automatic tenant business-data rights. Candidate design: separate platform grants/audit from tenant roles. No physical shape approved.
- **School permission scope:** Release 1 tenant/school grants, never implicit from `school_id=NULL`. Cross-school shared identities have masked duplicate matching and workflow-authorized detailed access; campus is an optional placement attribute, validated by dated school-campus assignment.
- **Admissions before student creation:** application-related fees may be collected before a permanent Student ID exists. A proposed application-linked finance identity would preserve obligations/payments/receipt history, then link on confirmation; decide physical relationships with the financial posting model before DDL. School-configurable disposition remains subject to applicable law.
- **Admission identity and numbering:** preliminary duplicate review before confirmation-dependent payment, replay-safe final duplicate verification, imported-number collision protection and independent stable numbering series with format versions are **required design outcomes**, with exact algorithms OPEN.
- **Fees:** cumulative concession limits are approved. One signed ledger column is insufficiently specified for both outstanding receivables and unapplied payments; a validated two-balance posting matrix and table shape are **BLOCKED-FIN** before fees development. Receipts do not independently post to balance.
- **Audit/automation:** platform-level events cannot be forced into tenant-only non-null organization keys. Define platform and tenant event ownership; define durable job owner/fencing, outcome idempotency and exception/work-item representation before the first implementation needing them.
- **Remaining guards:** API contract, tenant-safe data access, Next.js private cache isolation and MariaDB-backed CI are specification/acceptance gates, not implemented facts.

**Reference filename:** This aligned package uses `SCHOOL-ERP-CP004-LOGICAL-DATABASE-BLUEPRINT.md` (without `-R2` in the filename), retaining its R2 internal document identity.
