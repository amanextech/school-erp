# School ERP — Architecture Decision Register

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

**Status:** Approved baseline as of 2026-12-07: ADR-001 through ADR-014 (14), Checkpoint 003-A through 003-F (59), Checkpoint 004-A through 004-E (21), and Checkpoint 004-F (8) — **102 approved decision records total** (historical checkpoint baseline, unchanged). See the [roadmap](IMPLEMENTATION-ROADMAP.md) for verified foundation status.

**Later records (15 December 2026):** `PSR-01`–`PSR-04` (`PRODUCT-SCOPE-REVISION-001`) are approved Product Owner scope and sequence decisions recorded at the end of this register; the count below is the historical 10 December figure and was not recomputed for intervening entries.

**Later approved records (counted from this register, 10 December 2026):** `M1A-PO-01`–`05` (5), `M1A-CLOSE-01`–`04` (4), `AUTH-SEC-004` (1), the `FOUNDATION-CLOSURE-002-ACCEPT` platform-operator verified-email rule (1), `CAT-001`–`007` (7) and `BRD-001` (1) — **19 records**, giving **121 approved decision records** in total. Not counted: the Milestone 1A engineering acceptances (engineering baseline, not product decisions) and `FOUNDATION-FIX-001` (proposed engineering record). Historical records are not renumbered.

## Implementation status

For current implementation, verification, and blocker status, see [docs/completed-work/PROJECT-STATUS.md](completed-work/PROJECT-STATUS.md). (Historical 10 December 2026 foundation checkpoint snapshots were superseded by the permanent engineering knowledge base under `docs/completed-work/`.)

## Existing architecture decisions

| ID | Status | Decision / constraint | Consequence |
|---|---|---|---|
| ADR-001 | APPROVED | One customer/tenant has a top-level organization (trust, society, school group or standalone school entity). | Support both groups and standalone schools; do not require trust terminology. |
| ADR-002 | APPROVED | Organization can manage multiple schools; each school can have different departments. Users can manage several schools. | Flexible, permission-aware hierarchy editor; no fixed school count. |
| ADR-003 | APPROVED | Customers control supported organizational structures and operating rules via UI. | Vendor support not required for routine changes; audit and guardrails. |
| ADR-004 | APPROVED | Business Rules/Policy Engine and Automation Engine are separate cooperating capabilities. | Rules determine decisions; scheduler/events/workers execute actions. |
| ADR-005 | APPROVED | Human-by-exception with sensitive-action approvals and audit. | Automatic when safe; discretionary/regulated actions remain controlled. |
| ADR-006 | APPROVED | Release 1 business modules are Admissions, Student Management, Student Fee Management. | Do not implement full accounting or unrelated modules. |
| ADR-007 | APPROVED | Web MVP first; mobile Android/iOS apps later. | Responsive web approvals are in scope. Native apps are deferred. |
| ADR-008 | APPROVED | English UI, Unicode student/guardian/school data (English/Gujarati/Hindi). | Forms, storage, search and documents must handle Unicode. |
| ADR-009 | APPROVED | FastAPI/Python backend; Next.js/React/TypeScript frontend; Docker MariaDB locally; uv and pnpm lockfiles. | Preserve established technology baseline unless approved. |
| ADR-010 | APPROVED | Single Git repo, controlled feature branches; `main` for approved integrated code. No worktrees except the `Main`/`Student` pair (`INT-12`). | Agents never commit/push/merge without explicit authorization. |
| ADR-011 | APPROVED | Fast CI and Full CI on GitHub Actions; verify via Windows PowerShell CLI; no automatic production deployment. | Maintain checks, caching and explicit release gate. |
| ADR-012 | APPROVED | Synthetic 3-school/3,000-student pilot environment. | Strict production/test data isolation. |
| ADR-013 | APPROVED | Regulatory changes apply to institutions within the regulation's actual scope, not automatically all customers. | Separate central product capability releases from institution-level effective policy configuration. |
| ADR-014 | APPROVED | Finance Release 1 = student fees only. | Student fee ledger is in scope. General Ledger, payroll and vendor expenses are deferred. |

## Product catalogue and package architecture — 10 December 2026

**Approved product direction:** The [Master Product Module Catalogue](PRODUCT-SCOPE.md#master-product-module-catalogue--approved-10-december-2026) is the authoritative long-term scope. It contains 4 core foundations, 18 business modules in five functional groups, 1 internal platform module, 15 shared capabilities and 3 interfaces. ADR-006, ADR-007 and ADR-014 continue to govern Release 1; catalogue approval does not expand the MVP or authorize implementation.

The following approved direction supplements the historical register without renumbering existing decisions:

| ID | Decision |
|---|---|
| CAT-001 | Maintain one common application and codebase. Authentication, Trust and School foundations are mandatory; roles and permissions remain shared foundational controls. |
| CAT-002 | Use the approved functional catalogue and stable product IDs for long-term planning. Keep technical module boundaries separate from commercial package definitions. |
| CAT-003 | Sell business functionality through packages. Student Management and Student Fee Management must be sold together; neither may be sold independently. Earlier unrestricted individual-module and fee-only sale proposals are superseded. Other package compositions, including Admissions placement, remain open. |
| CAT-004 | Support predefined and customized packages within approved dependency rules, with Trust-wide and school-specific entitlements administered centrally through internal Platform Administration. |
| CAT-005 | Enforce commercial entitlements independently of roles, permissions and tenant/school boundaries, including APIs, jobs, reports and exports. Preserve canonical student identity and reusable shared data services; exact shared capability boundaries remain open. |
| CAT-006 | Preserve historical records on module disablement or expiry, subject to applicable retention and lawful deletion requirements. Separate entitlement enforcement from pricing and billing. Pricing, grace periods, detailed lifecycle and billing policies are deferred. |
| CAT-007 | Complete School Foundation before full Platform Administration and subscription management; establish entitlement enforcement before optional business-module customer acceptance. Preserve web-first delivery and separate implementation approval gates. |

**Design still open:** final commercial package definitions, exact dependency/precedence rules, subscription administration permissions, entitlement schema/API contracts, lifecycle and historical access policy. No database, code, Git or release operation is authorized. The historical 102-decision checkpoint count remains unchanged; CAT-001–CAT-007 are later catalogue alignment records.

## Product identity — 10 December 2026

Approved by the Product Owner in `BRAND-001`; supplements the register without renumbering existing decisions.

| ID | Decision |
|---|---|
| BRD-001 | The product is branded **VEENAKSHARA** (वीणाक्षर). The approved artwork in `web/public/brand/` and [BRAND-GUIDELINES.md](BRAND-GUIDELINES.md) are authoritative; the logo is not redesigned and derived variants (emblem, favicon) are extracted from the approved vector artwork. Brand colours (Navy `#082A59`, Purple `#560773`, Gold `#FFB000`) are tokens in the existing frontend design system, used selectively; semantic status colours are unchanged. The application bar shows the emblem, product name and the current authorized institution (school, Trust or "Platform Administration"), taken only from server-reported session data. Technical identifiers (repository, packages, API paths, cookies, environment variables, database objects, Docker names, migrations, permission codes, activity IDs) are not renamed. Trademark (no ™/®), domain and tagline remain pending. |

The historical 102-decision checkpoint count remains unchanged; BRD-001 is a later product-identity record.

## Checkpoint 003-A and 003-B — Organization and permissions

### 003-A — Organization and academic structure

| ID | Decision | Requirements and constraints |
|---|---|---|
| 003-A-01 | Multi-tenant organization | A tenant represents a standalone school or an organization operating multiple schools. Enforce tenant isolation while allowing different structures. |
| 003-A-02 | School and campus identity | Give the school a stable identity distinct from its physical campus and management structure. Multiple schools may share a campus. |
| 003-A-03 | Academic hierarchy | Configure academic levels, departments, classes, sections, streams and progression paths by school. Board affiliation alone determines no class-to-stage mapping. |
| 003-A-04 | Editable board templates | Provide editable CBSE, CISCE and GSEB starting templates. Schools may rename, reorder and modify supported units. |
| 003-A-05 | Historical academics | Preserve effective-dated enrollments and historical structure references when units change. |

### 003-B — Roles and delegated administration

| ID | Decision | Requirements and constraints |
|---|---|---|
| 003-B-01 | Super Admin authority | Trustees typically hold trust-wide Super Admin authority subject to tenant, statutory and security safeguards. AMANEX platform operations have separate authority and no routine access bypass. |
| 003-B-02 | School-scoped Admin *(Superseded in part by `AUTHORITY-ALIGNMENT-001`, 15 Dec 2026)* | Principals have extensive operational and delegated administrative autonomy in their assigned Schools; governing Principal and Trust Super Admin appointments remain reserved governance. |
| 003-B-03 | Designation and role | Job title grants no technical permissions. A principal can receive Super Admin authority only through explicit authorized assignment. |
| 003-B-04 | Roles and delegation | Authorized administrators configure supported roles, permissions and delegation. The approximate 95%/5% authority philosophy guides design without hardcoded permission proportions. |
| 003-B-05 | Controlled invitations and privilege changes | Authorized invitations specify role and access scope. Authenticate, authorize and audit elevation. Enforce separation of duties and block unauthorized self-elevation. |

## Checkpoint 003-C — Release 1 modules

See [Product Scope](PRODUCT-SCOPE.md) for the full functional requirements. Keep student identity, application, school admission, academic enrollment, GR Number, obligation, payment, receipt, refund, approval and audit entry conceptually distinct. Final entity relationships are part of technical design.

### Admissions

| ID | Decision | Requirements and constraints |
|---|---|---|
| 003-C-ADM-01 | Configurable admission stages | Configure stages, fields, documentation, checks and other supported requirements by school. |
| 003-C-ADM-02 | Offline examination | Track whether required, scheduled date/time, completion and marks. Use configured reminders for scheduled examinations. |
| 003-C-ADM-03 | Performance bands | Configure total and passing marks, ranges, labels and text colors. Reject gaps, overlaps and invalid boundaries. Display labels as well as color. |
| 003-C-ADM-04 | Calculated outcomes | Derive results from marks and published configuration. Labels and colors cannot change the passing threshold. |
| 003-C-ADM-05 | Examination override | Authorized Principal/Admin records mandatory remarks to approve the admission exception while preserving marks and calculated result. |
| 003-C-ADM-06 | Admission approval | Use school-configured automatic or manual approval. Route exceptions to an authorized human approver. |
| 003-C-ADM-07 | Admission confirmation | Automatically confirm once all applicable configured conditions, including verified payment where required, are met. |
| 003-C-ADM-08 | Student creation | Reuse application data to create the student and enrollment after confirmation. Route potential duplicates for review before creating or linking identities. |

### Student Management

| ID | Decision | Requirements and constraints |
|---|---|---|
| 003-C-STU-01 | Persistent Student ID | Preserve an immutable internal identity within the organization, separate from school admissions and enrollments. |
| 003-C-STU-02 | Admission Number | Generate with school-configured format and sequence. Issued numbers remain unchanged and are never reused. |
| 003-C-STU-03 | General Register | Each confirmed school admission has a General Register entry and a distinct GR Number, separate from Admission Number and internal Student ID. |
| 003-C-STU-04 | Alphanumeric GR Number | Store full numbers as text, generate new ones from school formats, preserve imports, enforce uniqueness within the register and prevent reuse for another student. |
| 003-C-STU-05 | Excel/CSV migration | Support reusable configurable mappings, validation, preview, approval, error reporting and audit. |
| 003-C-STU-06 | Same-trust transfer | Keep internal identity and prior school records. Create destination admission, GR and enrollment records. Previous fee liabilities remain with the originating school unless separately resolved. |
| 003-C-STU-07 | Bulk promotion | Prepare next-year enrollments using configured progression. Review and handle individual exceptions before applying promotions in bulk. |
| 003-C-STU-08 | Withdrawal and LC/TC | Use configurable checks, approvals and certificate layouts. Generate documents from existing records and retain history. |
| 003-C-STU-09 | Readmission | Reuse internal Student ID and create appropriate admission/enrollment records. Verify applicable GR requirements before defining reuse or issuance semantics. |

### Student Fee Management

| ID | Decision | Requirements and constraints |
|---|---|---|
| 003-C-FEE-01 | Fee structures | Configure by school, year, class, category and other supported criteria. Assign automatically with authorized student-specific exceptions. |
| 003-C-FEE-02 | Instalments | Configure due dates and amounts for standard and custom schedules. |
| 003-C-FEE-03 | Fee heads | Create, rename, update and deactivate permitted heads while retaining issued records' historical meaning. |
| 003-C-FEE-04 | Concessions | Calculate fixed or percentage concessions from eligibility and enforce role, amount, percentage and category limits. Partial payment leaves a balance unless a concession is authorized. |
| 003-C-FEE-05 | Late fees | Calculate permitted fixed, daily, percentage or other supported penalties, subject to effective rules, grace periods, caps, waivers, approvals and applicable regulations. |
| 003-C-FEE-06 | Verified collections | Enable permitted cash, cheque, bank transfer, UPI and gateway methods by school. Require method-appropriate confirmation. F04 governs activation. |
| 003-C-FEE-07 | Fee receipts | Generate PDFs upon verified confirmation with school-configurable numbering and layouts. Preserve issued originals and audit corrections. |
| 003-C-FEE-08 | Partial payment allocation | Automatically allocate using configured priorities and allow authorized, auditable adjustments. |
| 003-C-FEE-09 | Refunds and reversals | Apply eligibility, calculation, permitted disbursement and approval rules. Verify disbursement before completing refunds and preserve originals. |
| 003-C-FEE-10 | Multilingual reminders | Use configured recipients, schedules and channels plus English, Gujarati and Hindi templates. Recheck current payment status. |
| 003-C-FEE-11 | Dashboards and reports | Provide scoped school and consolidated views, filters and PDF/Excel exports. |
| 003-C-FEE-12 | Scheduled reporting | Configure report type, frequency, recipients and secure delivery. Enforce current recipient access. |
| 003-C-FEE-13 | Student fee ledger | Record obligations, payments, concessions, penalties, waivers, adjustments, refunds, reversals and opening balances chronologically and derive outstanding balances. A full General Ledger is deferred. |
| 003-C-FEE-14 | Opening balances | Migrate with validation, preview, approval and audit history. |

## Checkpoint 003-D — Rules, approvals and automation

See the [automation charter](AUTOMATION-PRINCIPLES.md) for execution safeguards.

### D01 — School-Configurable Rules

**Decision:** Supported admission, student and fee rules shall be configurable through authorized frontend interfaces without developer intervention for ordinary policy changes.

**Implications:** Configuration models, validations, permission checks and clear administrator-facing controls are required.

### D02 — Automatic Execution

**Decision:** Approved rules shall execute automatically through event-based or scheduled mechanisms as appropriate.

**Implications:** Reliable background execution, safe retries, idempotency, duplicate prevention and observable job history are required.

### D03 — Configurable Approval Workflows

**Decision:** Schools shall configure approval conditions, approver authority, limits, escalation and supported multi-level workflows.

**Constraints:** Unauthorized self-approval, privilege escalation and bypass of mandatory controls are prohibited.

### D04 — Mobile and Desktop Approvals

**Decision:** A common approval service and mobile-responsive web approval inbox shall support authorized decisions from smartphones, tablets and desktop computers.

**Implications:** Approval records are centralized and workflows continue automatically following valid authorization.

**Deferred:** Native mobile applications and associated native push-notification capabilities.

### D05 — Exceptions and Overrides

**Decision:** Legitimate exceptional operations may proceed through authorized, auditable exception workflows where permitted.

**Implications:** Capture reasons, original values, requesters, approvers, timestamps and affected records.

### D06 — Rule Changes and Historical Versions

**Decision:** Supported rule changes shall support controlled publication, effective dates, approval where required and preservation of previous versions.

**Constraints:** Historical financial and academic records must not be silently rewritten when future policies change.

## Checkpoint 003-E — Data, security and privacy

### E01 — Trust and School Data Separation

Strict tenant isolation and school-scoped authorization shall apply across backend APIs, queries, documents, reports, exports and automation.

### E02 — Database Design

The approved MariaDB technology shall support immutable internal identifiers, separate business identifiers, historical records, tenancy boundaries and transactional integrity.

Physical schema, ORM and final entity relationships remain subject to Checkpoint 004 technical design.

### E03 — Login and Account Security

Secure authentication, password recovery, session management and suitable verification of sensitive changes are required. *(The earlier "privileged-user MFA" wording is **superseded** by AUTH-SEC-004, 9 December 2026: no authenticator-app/TOTP or MFA requirement exists; sensitive changes use fresh reauthentication by password or a one-time code to the account's own verified email/mobile.)*

### E04 — Student Data Protection

The architecture shall support appropriate personal-data protection controls, including minimization, access restrictions, retention, notices, consent where applicable and relevant Indian privacy obligations.

Exact statutory interpretations require verification before production use.

### E05 — Documents, Backups and Recovery

Student documents shall be privately stored and accessed through authorization controls.

Backup protection, recovery procedures and restore testing are required.

Production storage provider and infrastructure details remain separately decidable.

### E06 — Audit and Compliance Safeguards

Sensitive operations, approvals, financial changes, role changes and automation effects shall be auditable.

Mandatory statutory and platform security requirements cannot be bypassed through ordinary administrative approval.

Validate tenancy and permissions server-side for interactive operations and workers. Test cross-tenant and cross-school denials. Separate credentials and data across demo, development, staging and production. Sensitive student and guardian data require access minimization.

## Checkpoint 003-F — Pilot and release

### F01 — Release 1 Scope

Admissions, Student Management and Student Fee Management are the only primary Release 1 functional modules, together with their essential shared capabilities.

### F02 — Three-School Pilot

Test with three differently configured fictional schools representing GSEB, CBSE and CISCE, using approximately 3,000 fictional students.

### F03 — Automation and Regression Testing

Test successful workflows, failures, retries, duplicate prevention, financial correctness, tenant isolation, approvals and historical integrity.

### F04 — External Service Rollout

Messaging and payment integrations shall be designed for controlled activation.

Provider selection and activation require separate configuration, verification and approval.

Unverified payment events must not be treated as confirmed collections.

### F05 — Mobile and Language Scope

Release 1 shall provide a responsive English-language web interface and support English, Gujarati and Hindi data/templates.

Native Android and iOS applications are deferred.

### F06 — Go-Live Controls

Production deployment requires explicit owner authorization after acceptance, security, migration, backup/recovery, integration and operational readiness checks.

## Checkpoint 004 — Approved Technical Architecture Baseline

**Approval status:** All 21 decisions below are **APPROVED** by the Product Owner on 2026-12-07. They establish architectural direction; schema migrations, application code, external provider selection, deployment and Git operations are **not authorized** by this approval. Decisions 004-A-01 through 004-E-04 supplement, and do not supersede, the Checkpoint 003 business requirements and ADR-001 through ADR-014.

### 004-A — Tenancy, Organization and Student Data Model

| ID | Status | Approved decision | Constraints and implementation implications |
|---|---|---|---|
| **004-A-01** | APPROVED | One shared MariaDB database with strict tenant-scoped data and school-level backend authorization. | Tenant-owned data has an enforceable organization scope; school-specific data has applicable school scope. Cross-tenant and unauthorized cross-school access must be denied by the backend, including jobs, exports, files and reports. Physical schema and query enforcement implementation remain for detailed design. |
| **004-A-02** | APPROVED | Schools and campuses have a **many-to-many** relationship: schools may use multiple campuses and campuses may serve multiple schools. | Model separately identified schools, campuses and tenant-scoped assignments; preserve assignment history and effective dates. Shared physical location must not confer user/data access between schools or tenants. Do not assume a school has only one campus. |
| **004-A-03** | APPROVED | Each student has one persistent internal identity **within a tenant**, associated with separate school admissions and academic enrollments. | School transfer/readmission retains internal identity and all historic admissions, GR references and fees. Possible duplicate student matches require authorized verification; do not automatically merge. There is no approved cross-tenant universal student identity. |
| **004-A-04** | APPROVED | Each academic-year enrollment is an independent historic record with school, class, section and applicable dates. | Preserve previous enrollments through promotion, transfer, withdrawal and readmission. Do not represent history solely by overwriting current-class fields. Exact allowed overlap and transition rules remain for design. |
| **004-A-05** | APPROVED | Maintain **separate school-scoped numbering registers** for Admission Numbers, GR Numbers and Fee Receipt Numbers, with transactional allocation, uniqueness and non-reuse safeguards. | Keep business identifiers separate from immutable database keys; honor individually configured prefix/suffix/sequence/width and historical imported GR values. Handle concurrency, retries and abandoned allocations safely; exact readmission GR rules require regulatory verification. |

### 004-B — Authorization, Authentication and Audit

| ID | Status | Approved decision | Constraints and implementation implications |
|---|---|---|---|
| **004-B-01** | APPROVED | Every relevant backend data operation enforces tenant scope, assigned-school scope and action-specific permissions. | Applies to reads, writes, background workers, files, reports, bulk actions and exports; frontend filtering alone is never security. Reject unauthorized scopes and test tenant/school isolation. |
| **004-B-02** | APPROVED | Roles contain configurable permissions; user-role assignments are explicitly scoped to tenant and relevant school(s). | Preserve distinction between job designation and ERP role; trustee Super Admin is tenant-wide, principal Admin normally school-scoped; prevent self-elevation and unauthorized privilege grants. Exact permission catalog and delegation rules remain for design. |
| **004-B-03** | APPROVED | Central authentication and session management with secure cookies, server-side access checks and ~~MFA for privileged users~~ *(MFA element superseded and removed by AUTH-SEC-004, 9 December 2026; see the AUTH-SEC-004 entry below)*. | Define secure session expiry, invalidation and recovery. Identity provider, session persistence and browser/API topology remain open (the MFA-method question is closed by removal); do not imply that cookie security alone replaces CSRF defenses or authorization. |
| **004-B-04** | APPROVED | Sensitive audit events are **append-only** and capture actor, action, organization/school scope, timestamp, applicable policy version and relevant before/after context. | Protect audit records from ordinary edits/deletion; minimize sensitive payloads; support service actors, failures and correlation. Retention and tamper-evidence details remain for design/legal verification. |

### 004-C — Fee Ledger and Financial Integrity

| ID | Status | Approved decision | Constraints and implementation implications |
|---|---|---|---|
| **004-C-01** | APPROVED | An auditable student-fee transaction ledger is the financial source of truth; reports/balances derive from it or from verifiably reconciled projections. | Never treat an editable current-balance field as authoritative. Full General Ledger remains out of MVP. Ledger tracks assessed obligations, payments, concessions, penalties, adjustments, refunds and opening balances. |
| **004-C-02** | APPROVED | Model verified payments separately from their allocations to fee obligations, including partial and split allocations. | An accepted partial payment does not imply a concession. Prevent duplicate confirmation/allocations; ensure allocation totals do not exceed available verified payment value and follow authorized school policy. |
| **004-C-03** | APPROVED | Corrections use recorded adjustments, reversals and refunds while preserving original financial transactions. | Do not overwrite issued receipts or historical source transactions. Refund completion requires confirmed disbursement; authorized approval and reason trails are retained. |
| **004-C-04** | APPROVED | Fee policies are effective-dated and versioned; already assessed obligations preserve the applied policy basis unless an authorized adjustment is recorded. | Future rule edits must not silently recalculate historic fees. Store/reference relevant policy version and adjustment lineage; exact recalculation cases are a design question. |

### 004-D — Configurable Policies, Approvals and Automation

| ID | Status | Approved decision | Constraints and implementation implications |
|---|---|---|---|
| **004-D-01** | APPROVED | Use structured, typed, validated school policy templates with tenant, school, academic-year and effective-date applicability. | Support school self-service without arbitrary user-supplied executable code. Validation, preview, versioning and authorization are required. |
| **004-D-02** | APPROVED | One centralized approval model and Operations Inbox manages authorization, escalation, mandatory remarks when applicable, decision history and workflow continuation. | Reuse across Admissions, Student Management and Fees; one decision must not be applied twice across devices; separation of duties and statutory safeguards persist. |
| **004-D-03** | APPROVED | Initial automation uses durable **MariaDB-backed events/jobs**, a **Python worker and scheduler**, with retries, idempotency, observability and failure escalation. | Persist job state; prevent duplicate fee/receipt/admission effects on retries; validate tenant and school scope for workers. Specific tables, locking, scheduling libraries and deployment details remain for design. This supersedes only the previous *proposed* automation implementation mechanism, not business policy. |
| **004-D-04** | APPROVED | Mandatory applicable regulations take precedence; valid school-specific policies override broader approved defaults under explicit conflict/precedence rules. | Verify legal applicability by institution/board/region/effective date. A school cannot override mandatory law or security requirements. Detailed precedence and collisions remain for technical design. |

### 004-E — APIs, Documents, Migrations and Delivery

| ID | Status | Approved decision | Constraints and implementation implications |
|---|---|---|---|
| **004-E-01** | APPROVED | Next.js and FastAPI communicate through **versioned REST APIs** with published **OpenAPI contracts**, consistent validation, authorization and error formats. | Backend remains authoritative for permissions and rules. API shapes, versioning scheme, pagination, schema/client generation and error codes remain for design. |
| **004-E-02** | APPROVED | MariaDB stores document metadata, ownership/scope and access references; private file bytes are stored **outside the database**, subject to backend authorization. | Apply tenant/school/document-level access on uploads and downloads; avoid public unrestricted links. Production storage provider, encryption/key and retention details remain open. |
| **004-E-03** | APPROVED | Database changes use ordered, version-controlled migrations with deployment verification and rollback/recovery planning. | No manual ad hoc production schema edits. Not every MariaDB DDL migration is transactionally reversible: verify backups and a safe forward/restore strategy before deployment. No migrations are authorized now. |
| **004-E-04** | APPROVED | Implement in controlled increments, validate with synthetic multi-school pilot data, and require explicit Product Owner acceptance before release. | Maintain CI and governance gates; architecture approval is not implementation or production authorization. No feature expansion or Git writes implied. |

### Checkpoint 004 — Unresolved design and verification matters

The following remain **OPEN**, despite approval of the above direction. Document solutions during subsequent technical specification and seek authorization for consequential or production-impacting choices:

- **Data model:** entity/table names, FK/index designs, tenant-scoped uniqueness, transaction boundaries, campus assignment constraints, academic enrollment overlaps, identity-matching rules and numbering concurrency/sequence gaps.
- **Fees:** ledger entry/obligation semantics, allocation transaction isolation, correction lineage, reconciliation strategy, historical recalculation cases and calculation rounding/edge cases.
- **Security:** authentication provider/library, session persistence, secure cookie and CSRF model, ~~MFA implementation~~ (withdrawn: AUTH-SEC-004), policy/role delegation matrix, audit retention and tamper resistance.
- **Automation:** job schema, claim/lock semantics, retry/backoff limits, scheduler/tooling, error ownership, policy precedence conflict cases and cross-module event contracts.
- **Integration:** endpoint request/response schemas and OpenAPI version policy, API deployment topology, private document storage provider, payment/messaging providers and external activation.
- **Compliance:** applicable school GR/readmission rules, permitted fee penalties, children's data protection and retention requirements; confirm with appropriate authoritative sources before production.

**Approval boundary:** No application code, schema migrations, infrastructure/provider commitments, deployment or Git operations are authorized by these records. See [Product Scope](PRODUCT-SCOPE.md), [Automation Principles](AUTOMATION-PRINCIPLES.md) and [Implementation Roadmap](IMPLEMENTATION-ROADMAP.md).

## Technology baseline (locally confirmed)
- Root: `D:\School-ERP`.
- Frontend `web/`: Next.js 16.5.0, React 19.3.1, TypeScript 5.9.3, Tailwind CSS 4.3.3, pnpm 12.30.1; use `next typegen` before clean-state TypeScript CI.
- Backend `backend/`: Python 3.13.18, FastAPI 0.165.2, Uvicorn 0.55.0, uv-managed.
- Local Docker MariaDB 11.8.10 `school-erp-mariadb`, persistent named volume; do not modify without specific authorization.
- CI baseline merged to `main` at merge commit `0d21041` via PR #1 on 2026-12-07; Prior checkpoint records report success for Fast CI and Full CI. This consolidation verified the merge and tracked workflows locally. No deployment automation or hosting decision approved here.

## Regulatory rule deployment distinction
Changes that existing templates support are configured by properly authorized customers, with effective dates and applicability. Regulatory changes requiring new code are implemented and tested in one shared product release, then activated only for legally applicable institution scopes. Do not assume all Indian schools are under identical rules.

## Open Technical and External Decisions

The following items are not finalized merely by approval of Checkpoint 003:

- Detailed MariaDB physical schema
- ORM/database access library
- Final API shapes
- Tenant authorization implementation details
- Production hosting provider and deployment topology
- Production private document storage provider
- Payment provider and commercial terms
- SMS/WhatsApp provider selection
- Exact statutory and board compliance implementation
- Regulatory record-retention schedules
- Detailed backup and disaster-recovery design

These must be resolved during technical design or later approved implementation activities.

Do not treat open technical details as permission to reopen already approved product requirements.

- **Technical design:** hierarchy depth and moves/merges, optional campus-at-placement details (campus many-to-many cardinality approved by 004-A-02), school codes and branches, role and approval matrix, rule precedence and inheritance, fee calculation edge cases, event/job/notification contracts, migrations, and release topology.
- **Regulatory verification:** school/board register and readmission requirements, permissible penalties, legal basis for student data, notices, consent, privacy controls and retention. Verify applicable obligations before using real records.
- **External rollout:** commercial and technical integration choices, environment setup and actual pilot onboarding dates. F04 governs activation.

---

## Checkpoint 004-F — Approved independent-review follow-up (7 December 2026)

**Authority:** Product Owner explicitly selected Option A for each of D01–D08. The following eight approved records supplement, and do not supersede or renumber, the existing 94 records. **Total approved decision records: 102.** Physical table design, API implementation, provider selection and Git operations remain separately gated.

| ID | Status | Binding product decision | Consequences / limitations |
|---|---|---|---|
| 004-F-01 | APPROVED | Release 1 staff role assignment is at organization and school scope; department/class-specific access grants are deferred. | Preserve a future extension path; school permission does not override action-level privacy restrictions. |
| 004-F-02 | APPROVED | AMANEX support access to customer data is exceptional: specifically authorized, scoped, time-limited, reasoned, revocable, fully audited and customer-visible. | Platform provisioning identity never silently grants school record access; support grant mechanism remains to be technically designed. |
| 004-F-03 | APPROVED | Release 1 admission applications are created and managed by authorized school staff. | Public parent submissions, parent portal and parent self-service online payment are deferred; staff may record supported verified payment methods. |
| 004-F-04 | APPROVED | Admission/application-related fee refund or retention is school-configurable only within applicable law. | Support money received before permanent student identity/confirmed admission; preserve original financial history and pending disposition. |
| 004-F-05 | APPROVED | Student/guardian identities may be tenant-wide, but school record visibility is restricted. | Duplicate searches reveal only minimized/masked matches; detailed linking or transfer requires authorized workflow. |
| 004-F-06 | APPROVED | Sensitive approvals escalate to an appropriately authorized Trustee/Super Admin, with a separately approved fallback for each action when necessary. | No general self-approval or silent override; reason, actor, time and decision remain auditable. |
| 004-F-07 | APPROVED | Campus attribution for student/enrollment placement is supported but optional. | Validate that referenced campus belongs to a dated school-campus assignment; do not infer wider access from campus. |
| 004-F-08 | APPROVED | Concession authority is assessed against cumulative concession effects within the applicable school/year/obligation policy scope. | Splitting requests cannot bypass approval authority; stacking, assessment base, and reversal calculations remain for the fee design gate. |

**Preservation rule:** The earlier 94 approved IDs remain immutable. These additions do not approve any physical schema, provider, delivery, migration or financial posting matrix.

---

## Milestone 1A — Accepted Technical Decisions & Minimum API Conventions

**Status:** `ACCEPTED — ENGINEERING BASELINE FOR M1A` (Product Owner, 7 December 2026, with the Foundation 2A authorization `SCHOOL-ERP-M1A-FOUNDATION-2A-001`). These are engineering acceptances, not new product decisions: they implement, and do not modify or renumber, the **102 approved decision records** above. Acceptance is not implementation: each foundation needs its own authorization, and this section authorizes no work, CI YAML change or Git write. Milestone 1B (including `G09`) and financial decisions remain open.

| Decision Area | Accepted Technical Choice | Status | Mandatory Verification / Gate |
|---|---|---|---|
| **G11 — DB Access & Migrations** | **SQLAlchemy 2.x** (typed models) + **Alembic** (ordered migrations) + **PyMySQL**, initially **synchronous** on Python 3.13 / MariaDB 11.8. Surrogate `BIGINT UNSIGNED` PKs; `DATETIME(6)` UTC; `utf8mb4` / `utf8mb4_unicode_ci`; `DECIMAL(18,2)` + `CHAR(3)` for future money; service-layer `commit()`/`rollback()`; separate `migrator` (DDL) vs `app` (DML, no audit `UPDATE`/`DELETE`) DB privileges; forward-fix + backup recovery. | ACCEPTED (engineering baseline) | Verify SQLAlchemy 2.x + Alembic + PyMySQL against local Docker MariaDB 11.8.10; test `migrator` vs `app` privileges and recovery. |
| **G15 (M1A) — Tenant & School Isolation** | Every tenant table carries `organization_id NOT NULL`; school tables carry `school_id NOT NULL`. Composite parent keys `(organization_id, id)` and `(organization_id, school_id, id)` enforce structural tenant/school equality in MariaDB. Server-side `AuthContext` (never client-trusted) is mandatory on all repository/service calls; missing context fails closed. Cross-tenant denials log redacted events without disclosing target existence. | ACCEPTED (engineering baseline) | Verify MariaDB 11.8.10 composite FK behavior and run negative cross-tenant/cross-school isolation tests. |
| **M1A — Roles & Scope (`004-F-01`)** | Single `role_assignment` table with `scope_type` (`TENANT` \| `SCHOOL`) and `CHECK ((scope_type = 'TENANT' AND school_id IS NULL) OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL))`. Drop `school_access_assignment` and `role.is_super_admin` shortcut; use `role_permission` + protected system role. Block school-admin edits to tenant roles, delegation above assigner ceiling, self-elevation, and removing the last active Tenant Super Admin. | ACCEPTED (engineering baseline) | Test `CHECK` constraint, ceiling enforcement, self-elevation denial, and last-admin protection. |
| **M1A — Platform Owner, Support & Bootstrap (`004-F-02`)** | Separate `platform_operator` / `platform_role_assignment` from tenant `organization_membership`. Platform identity has zero default tenant data access. Exceptional support uses `support_access_grant` (customer-authorized, scoped, reasoned, time-limited, revocable, customer-visible, audited). Bootstrap via CLI/single-use hashed token (no hardcoded/default passwords) to create initial Platform Owner, who provisions orgs and invites first Trust Super Admin. | ACCEPTED (engineering baseline) | Verify zero default tenant access, grant expiry/revocation fail-closed, and credential-free bootstrap. |
| **M1A — Audit Ownership (`004-B-04`)** | **Option A: Separate `platform_audit_event` / `platform_security_event`** from tenant-scoped `audit_event` / `security_event` (`organization_id NOT NULL`). Capture `actor_type`, `actor_id`, `action_code`, `subject_kind`, `subject_id`, `occurred_at` (UTC), `correlation_id`, redacted `before_after_json`, and `policy_version_id`. Consequential mutations roll back if audit write fails; `app` DB role has `INSERT`/`SELECT` only. | ACCEPTED (engineering baseline) | Verify `app` DB role cannot `UPDATE`/`DELETE` audit rows and platform events never leak into tenant queries. |
| **M1A — Minimum Shared API Conventions (`004-E-01`)** | `/api/v1/...` versioned REST; FastAPI OpenAPI 3.1 as contract source of truth; explicit server-validated org/school context; standard envelope `{ code, message, details, correlation_id }` (`400`/`422`, `401`, `403`, `404`, `409`); bounded `limit`/`offset` pagination `{ items, total, limit, offset }`; `Idempotency-Key` on retryable mutations; ISO-8601 UTC timestamps (`Z`); stringified `DECIMAL` for future money. | ACCEPTED (engineering baseline) | Lock OpenAPI conventions before M1A/M1B endpoint implementation; M1B cookies/CSRF remain gated on `G09` (the MFA element was withdrawn by AUTH-SEC-004, 9 December 2026). |

---

## Milestone 1A — Product Owner follow-up decisions on Foundation 2B (7 December 2026)

**Authority:** Product Owner, with authorization `SCHOOL-ERP-M1A-FOUNDATION-2C-001`. Numbered `M1A-PO-01`–`05` (answers to review questions F2B-Q1–Q5). They are separate from 004-F and do not renumber or change the **102 approved decision records** above.

| ID | Status | Binding decision |
|---|---|---|
| M1A-PO-01 (F2B-Q1) | APPROVED | A support grant lasts at most 7 days and may be shorter. It expires automatically. An expired grant is never reactivated by changing its expiry: renewal is a fresh decision and a new record, which may refer to the earlier one. Revocation is immediate. Changes to and use of support access are audited. |
| M1A-PO-02 (F2B-Q2) | SUPERSEDED (`AUTHORITY-ALIGNMENT-001`, 15 Dec 2026) | *(Historical)* Restricted campus structure, school codes, status, and school–campus links to organization level. Superseded by `DEC-02`, `DEC-03`, `DEC-04`, `DEC-06`, and `DEC-08` below. |
| M1A-PO-03 (F2B-Q3) | APPROVED | The platform has no ordinary authority to deactivate customer accounts. Only a narrow emergency security suspension exists: genuine emergency, explicit platform emergency permission, justification, stable incident reference, operator and time, defined affected customer and user, durable audit, customer notification or a durable obligation to notify, controlled review and release, no deletion of identity or memberships, no tenant access or impersonation, visible to authorized customer administrators subject to narrow confidentiality. It fails if it cannot be audited. |
| M1A-PO-04 (F2B-Q4) | APPROVED | Delegated authority cannot outlive its source. Temporary support access creates no lasting permission; a temporary permission cannot be made permanent through role editing; a temporary delegate cannot grant beyond their own authority, period or scope. **Clarified the same day:** this applies to time-limited delegators and support grants. A permanent appointment made by a permanent administrator survives that administrator. |
| M1A-PO-05 (F2B-Q5) | APPROVED | Remove `root@'%'` only after compatibility, an alternative administration and recovery path, a fresh protected backup, a disposable rehearsal, and working application and migrator access are all verified. |

### How they were implemented (engineering choices, not Product Owner decisions)

Status: implemented and tested on a local MariaDB 11.8.10 (migration `0004`). Not committed, not run on hosted CI, and not reachable over HTTP.

- Three database accounts: `school_erp_app` (ordinary data), `school_erp_authority` (the only application writer of users, memberships, roles, grants and suspensions), `school_erp_migrator` (schema and platform tooling).
- Event tables accept `INSERT` on named columns only, so no application account can edit, delete or back-date a record.
- Derived authority is recorded in `delegation_source` and re-evaluated on every operation. A grant must also expire within 7 days of the decision, so grants dated ahead cannot be stacked. Support grants made before `0004` give no access.
- Creating or widening roles and adding or restoring members requires authority without an end date.
- Emergency suspension needs the `PLATFORM_SECURITY` role, which a Platform Owner does not hold by default. It is not blocked by the last-administrator rule. `confidential` withholds the reason from the customer, never the fact.
- `audit.view` may be held organization-wide or per school and is not available to support grants.

### PROPOSED / OPEN

*The first, third and fourth items were decided later: see `M1A-CLOSE-01`–`04` below.*

- Whether releasing a suspension must be done by a second operator, and whether a suspension needs a review deadline.
- Notification delivery and recipients (Milestone 1B). Obligations are recorded as `PENDING`; nothing is sent.
- Audit retention, archival and tamper evidence against database administrators.
- How an organization recovers if its only administrator is suspended.

---

## Milestone 1A — Closure decisions (8 December 2026)

**Authority:** Product Owner, with authorization `SCHOOL-ERP-M1A-CLOSURE-001`. Numbered `M1A-CLOSE-01`–`04`. They do not renumber or change the **102 approved decision records** or `M1A-PO-01`–`05`.

### Approved policy

| ID | Status | Binding decision |
|---|---|---|
| M1A-CLOSE-01 | APPROVED | Releasing an emergency suspension needs a **different** authorized, active platform operator, with a recorded reason and time. An initial review is due within 24 hours; the review may decide that the suspension continues. A missed deadline becomes overdue and escalated, and releases nothing. Suspension and release are durably audited. No unauthenticated release endpoint. |
| M1A-CLOSE-02 | APPROVED | If the only Trustee/Tenant Super Admin is suspended, recovery is a controlled exception needing independent authorization, identity verification, a case reference, justification, separation of duties, platform and tenant audit and customer notification. No automatic replacement administrator, no unrestricted AMANEX permissions, no silent takeover, not usable for ordinary account administration; membership and assignment history are preserved. |
| M1A-CLOSE-03 | APPROVED (provisional period) | Plan to keep consequential business and security audit records for **seven years**. This is a planning period, **not** a verified legal mandate: Indian law including DPDP, other statutory periods, record category, data minimisation, legal holds and approved policies govern. No automated deletion or purging is implemented. |
| M1A-CLOSE-04 | APPROVED | A suspended authority source pauses dependent access. It resumes only if the original authority is still valid, unexpired and unrevoked, without longer duration or wider permissions or scope. Revocation and expiry are permanent. Permanent appointments by permanent administrators have their own life. |

### Implemented technical behaviour (engineering choices; migration `0005`)

Local only: not committed, not run on hosted CI, not reachable over HTTP.

- **01:** `review_due_at` is fixed at suspension plus 24 hours. `emergency.review` records an append-only `suspension_review` with `CONTINUE` or `RELEASE`; the operator who suspended can do neither, and database constraints refuse a release without an independent review. Overdue is derived when read (`emergency.list_overdue`, readable by `PLATFORM_SECURITY` and `PLATFORM_OWNER`); nothing is scheduled or sent.
- **02:** A release that would leave an organization with no administrator is **refused**, also when all its administrators are suspended. `recovery_case` records a request and an independent decision (neither the requester nor the suspending operator), with audit and pending notices. Approval changes nothing. The database allows only `NOT_VERIFIED` identity and no executed state.
- **03:** `app/audit/retention.py` maps each of the four event tables to a category and picks the policy version (`PROVISIONAL-2026-12`) from `occurred_at`. No schema change.
- **04:** Pause and resume follow from checking sources on every operation. In addition, delegated authority now counts only permissions whose grant has not changed since the delegation, so removing and re-adding one does not restore it, and a delegation stops if its source loses `role.assign` (support grants already required `support_grant.authorize`). No schema change.

### Deferred, and open

- **M1B, before recovery can be completed:** authenticated operators; identity verification by someone other than the requester; the execution step itself; notice delivery to a contact that does not depend on the suspended administrator. **Until then an organization's only administrator cannot be restored through the application.**
- **Release readiness:** legal verification of retention periods; finer retention categories, legal holds and any retention automation; tamper evidence against database administrators.
- **OPEN:** what recovery should do if the suspended person can never be restored (appointing a successor is **not** approved).

## AUTH-SEC-004 — Removal of TOTP/MFA (superseding entry, 9 December 2026)

**Status:** Product Owner direction recorded in the AUTH-SEC-004 assignment. Append-only: earlier statements are not rewritten.

- **Supersedes** the "MFA for privileged users" element of `004-B-03` and the MFA wording in the product-scope and Checkpoint 004 documents. Authenticator-app (TOTP) enrolment, verification, step-up, mandatory admin MFA, MFA recovery/removal and MFA key management are **removed, not deferred**. `004-B-03` otherwise stands (central authentication, secure cookies, server-side access checks).
- **Retained protections:** username/password, mobile OTP and email OTP login and registration; password recovery and change; server-side sessions, logout and revocation; verified contact linking; role/permission and tenant/school scope enforcement; support-grant validation; business approvals; CSRF; rate limiting; security events and append-only audit.
- **Reauthentication** replaces step-up: fresh password, or a one-time code to the account's own verified email/mobile, within 15 minutes.
- **Schema:** forward-only migration `0017`; no historical migration or audit record is altered.
- **Implication:** any future second-factor requirement needs a new Product Owner decision and a new design.

## FOUNDATION-FIX-001 — Trust Foundation corrections (9 December 2026)

**Status: engineering implementation record, PROPOSED for Product Owner confirmation. No product scope was added.**

- **Standalone onboarding:** persisted state machine (`onboarding_status` PENDING -> COMPLETE; organization INACTIVE until complete) with a unique idempotency key, because least-privilege database roles forbid a single transaction. Retries resume; nothing is duplicated.
- **One school per standalone-school organization:** enforced in the database (composite foreign key plus unique key on a generated column), not only in application code.
- **Approvals:** authority comes from a server-side registry; clients cannot supply the approving permission. The production registry is intentionally empty until the Product Owner approves approval types.
- **Migrations:** `0019` is forward-only; `0018` was made self-contained with a guarded downgrade (DDL unchanged).

## FOUNDATION-CLOSURE-002-ACCEPT — Platform operator verified email (10 December 2026)

**Status:** APPROVED by the Product Owner on acceptance of `FOUNDATION-CLOSURE-002` (10 December 2026). Append-only; supplements `003-B-01`, `004-F-02` and `AUTH-SEC-004`.

- Every platform operator must have an email address verified through this platform's own contact verification before holding any platform authority, **whatever the authentication method** (password, mobile OTP, external identity provider or none). Without it the operator is pending: platform roles are not effective and support grants are not honoured.
- An external identity provider's verified-email claim is **not** sufficient. A trustworthy, explicitly validated assertion may satisfy the requirement only through a separately approved identity-provider contract; none is approved, so the rule fails closed.
- Platform authority is never inferred from an email address or domain, and no email or mobile is marked verified automatically.
- Implementation and evidence: [PLATFORM-ADMINISTRATION.md](completed-work/PLATFORM-ADMINISTRATION.md).

## SECURITY-FOUNDATION-001 — Bot protection and application hardening (11 December 2026)

**Status:** the Product Owner's `SECURITY-FOUNDATION-001` assignment directed the use of Cloudflare Turnstile in Managed mode with server-side verification, OWASP ASVS Level 2 as a reference (no compliance claim), and the security-header, tenant-verification and documentation scope. The work is **implemented and verified locally; Product Owner acceptance is pending.** **No new approved decision record is added** — the count remains **121**. The engineering choices below are **ENGINEERING (pending acceptance)**, not product decisions; the future production Cloudflare posture is **PROPOSED**.

- Turnstile challenges only the public, unauthenticated, costly operations (password sign-in, sign-in and registration codes, username registration, password-recovery request); authenticated users are never challenged. The API verifies every token with Siteverify (hostname, action, single use, bounded timeout) and fails closed; staging/production refuse to start with protection off or with Cloudflare test secrets.
- Security headers on API and pages; the web CSP keeps `'unsafe-inline'` for scripts and styles as a documented exception required by Next.js Partial Prerendering.
- Mandatory security requirements for future modules (tenant/school scoping, non-disclosure, no PII in logs, sort allow-lists, isolation tests) are **documented requirements**, not yet implemented code.
- Full detail, evidence and limitations: [APPLICATION-SECURITY.md](APPLICATION-SECURITY.md).

## PRIVACY-LEGAL-001-BE — Legal and privacy foundation, backend (11 December 2026)

**Status:** implemented by Claude under the Product Owner's PRIVACY-LEGAL-001-BE assignment (LEGAL-001, PRIVACY-001); **accepted by the Product Owner for backend and database development scope on 11 December 2026 (GIT-CHECKPOINT-003); qualified legal review, publication and enforcement pending.** The Product Owner principles in that assignment (mandatory shared foundation; separate Fiduciary and Processor contexts; no unrestricted operator access; four distinct events — acknowledgement, Terms acceptance, purpose consent, withdrawal; no generic accepted flag; optional consent never a registration condition) are applied as directed. **No new approved decision record is added** — the count remains **121**. The items below are **ENGINEERING (pending acceptance)**:

- Versioned legal documents with immutable published versions (Markdown only, hashed), separate `PLATFORM_LEGAL_EDITOR` and `PLATFORM_LEGAL_PUBLISHER` roles, and an internal audience for future documents; migration `0021` publishes nothing.
- Append-only, minimal evidence tables for acknowledgement/acceptance and consent; no IP, user agent, headers or tokens stored.
- Registration activation controlled by `SCHOOL_ERP_LEGAL_ACCEPTANCE` (`optional` | `enforce`; production defaults to and requires `enforce`, failing closed with `503` until documents are published).
- Every seeded processing purpose has legal basis `REVIEW_REQUIRED`; no purpose is consent-based until legal review.
- Data-rights and grievance requests with per-request history, institution-only handling via new permissions `privacy_request.view` / `.manage`, `PLATFORM_PRIVACY` for platform-account requests only, and no automatic export or deletion.
- §15 correction: role-assignment and revocation routes check `role.assign` before revealing whether a role is the Super Administrator role or an assignment exists.
- Detail, legal caveats and launch dependencies: [PRIVACY-AND-DATA-PROTECTION.md](PRIVACY-AND-DATA-PROTECTION.md).

## PLATFORM-AUDIT-REMEDIATION-001 — Operator Invitation Delivery & Sole-Administrator Recovery Execution (14 December 2026)

**Status:** Product Owner approved on 14 December 2026 (`A02-01` & `A02-11`), implemented, disposable-verified, and activated on `school_erp_dev` (`0025_delivery_state_and_recovery_exec.py`).

- **`A02-01` (`0025` durable delivery state):** `platform_operator_invitation` persists `delivery_status` (`DISPATCHING` | `DISPATCHED` | `FAILED`, `NULL` preserved for historical rows), `delivery_attempts`, `last_delivery_attempt_at`, and sanitized `last_delivery_error`. Retries rotate `token_hash` atomically under `FOR UPDATE` (`MAX_DELIVERY_ATTEMPTS = 5`, `DISPATCH_STALE_SECONDS = 60` interruption recovery), and `_record_delivery_outcome` fences updates with `expected_token_hash`.
- **`A02-11` (`0025` sole-admin recovery execution):** `recovery_case` supports `RESTORE_ADMINISTRATOR` (creates `SuspensionReview(outcome='RELEASE')`, revokes active `AuthSession`s, releases `EmergencySuspension`) and `REPLACE_ADMINISTRATOR` (issues a `PENDING` recipient-bound `UserInvitation` via required `email_adapter` so replacement activation requires `accept_invitation` verification while leaving the original `EmergencySuspension` `ACTIVE`), with `PLATFORM_SECURITY` separation of duties, 24h `execution_expires_at`, single-use replay protection, and `RECOVERY_EXECUTED` `NotificationObligation`.

## FOUNDATION-REGRESSION-REMEDIATION-001 — Durable Implementation Decisions (14 December 2026)

**Status:** Approved implementation patterns verified under `FOUNDATION-REGRESSION-REMEDIATION-001` (accepted by Technical Architect for continued development; no new product or architecture decision record added).

- **Permission-aware School workspace rendering (`DEF-P3-001`):** `TrustShell` synthesizes minimal `Organization` header metadata from the verified `/auth/me` `membership` when `!can("organization.view") && canSomewhere("school.view")`, rather than unconditionally calling `GET /api/v1/organizations/{trustId}`.
- **No unnecessary organization-level permission expansion:** Principal and School-scoped roles are never granted `organization.view` implicitly; `GET /api/v1/organizations/{id}` continues to return `403` and sibling-School isolation remains enforced server-side.
- **Context-specific legal navigation (`DEF-P1-002`):** `LegalPageLayout`, `PublicLegalPage`, `LegalShell`, and `PlatformShell` (`from="platform"`, `?context=register`) preserve context-specific Back CTAs (`variant: "primary"` orange/black), omit Back CTAs on registration collection notices, validate return destinations against safe internal routes, and reuse the existing legal tab when switching documents from Platform context.
- **Permission-aware School selection (`OBS-P3-001`):** Staff invitations and role assignments use a permission-aware `<Select>` (`ScopeFields`) displaying authorized school `display_name` values rather than manual numeric `School ID` entry.
- **Personal profile editing safeguards (`OBS-P1-001`, `REM-NEW-001`):** `ProfileNameCard` (`/account`) edits only personal `first_name` / `last_name` via `PATCH /api/v1/auth/me/profile` without bypassing contact verification or modifying institutional authority, and avoids redundant `useSession().retry()` calls that unmount save feedback.
- **Evidence-based performance optimization:** Measured cold loads and transitions (`72–88ms`, `1–3` API calls in `expanded-p5.spec.ts`) are retained without speculative optimization.
- **Continued preservation of authorization freshness:** Effective permissions continue to be resolved from the database per request (`authz.access.resolve()`), with immediate session revocation on suspension or role withdrawal.

## AUTHORITY-ALIGNMENT-001 — Principal Autonomy, Single-Identity Workspaces & Delegated Administration (15 December 2026)

**Status:** Product Owner approved on 15 December 2026 (`DEC-01`–`DEC-08`); Database & Backend implemented and disposable-verified at candidate revision `0026` (`0026_authority_alignment_001.py`, persistent activation awaiting authorization); Frontend deferred.

- **`DEC-01` (Single Personal Identity with Multiple School Workspaces):** Every individual keeps one `user_account`, one unique `username`, and globally unique verified email/mobile contacts. Multi-School responsibilities use independent `RoleAssignment` scopes and server-issued, session-bound `WorkspaceContext` tokens (`X-Workspace-Context`, `GET /auth/workspaces`, `POST /auth/workspaces/select`) supporting concurrent browser tabs without merging cross-School permissions.
- **`DEC-02` (Protected Governing Appointments):** Appointing/removing `TENANT_SUPER_ADMIN` (`role.is_system_role`) and appointing/removing a School's governing Principal (`role_assignment.is_governing_principal`, reserved `school_principal.manage`) remain protected from ordinary Principal and delegated staff administration across all direct and indirect paths.
- **`DEC-03` (Comprehensive Principal Campus Authority):** `campus.manage` and `campus_assignment.manage` are school-applicable. Principals can atomically create Campuses for their School (`POST /schools/{id}/campuses`), manage exclusive Campuses, and manage their School's Campus assignments; shared-Campus master-data updates require `campus.manage_shared` or organization-wide `campus.manage`.
- **`DEC-04` (Delegated School Creation & Administration):** `school.administer` is school-applicable for School code and `ACTIVE`/`INACTIVE` lifecycle; `school.create` remains an explicitly delegable Trust-level permission that does not automatically grant access to the newly created School or governing Principal authority.
- **`DEC-05` (School Timezone & Local Calendar Foundation):** `school.timezone` (nullable) dynamically inherits `organization.timezone` when `NULL`, may be set to a validated IANA zone or cleared back to `NULL` via `PATCH /organizations/{id}/schools/{school_id}`, and never rewrites historical UTC instants or historical `DATE` records.
- **`DEC-06` (Extensive Principal Operational Autonomy):** `role.manage` and `membership.manage` are school-applicable; `role` carries `scope_type` (`TENANT`\|`SCHOOL`) and nullable `school_id` so Principals manage School-owned roles without touching Trust or sibling-School roles, and `POST /schools/{id}/members/{membership_id}/remove` revokes only that School's assignments.
- **`DEC-07` & `DEC-08` (School Data Isolation & Delegated Trust Administration):** Delegated Trust administrative permissions (`organization.manage`, `school.create`, `TENANT` `role.manage`) remain separate from School operational/financial data access, and active School `WorkspaceContext` isolates multi-School accounts per workspace.

## INDEPENDENT-AUTHORITY-REMEDIATION-001 — Assessment Remediation & Governance Alignment (15 December 2026)

- **Workspace Isolation (`F-01`, `F-03`, `0027` candidate):** Approval and Support-Grant routes enforce `require_active_tenant_user`; `CHOICE` users (`>= 1` `SCHOOL` + `>= 1` `TENANT` scope) require explicit `X-Workspace-Context`; candidate migration `0027` (`0027_workspace_context_integrity.py`) adds `uq_auth_session_user_id`, `fk_workspace_context_user_session`, and `ix_workspace_context_status_expires` (rehearsed on disposable MariaDB; persistent `school_erp_dev` remains at `0026`).
- **Pending Product Owner Decision — Governing Principal Cardinality (`F-11`):** The Technical Architect recommends one active governing Principal per School; however, no database uniqueness constraint or automatic revocation is implemented until explicitly approved by the Product Owner.
- **Revised Agent Responsibilities:** Recorded in root [AGENTS.md](../AGENTS.md) and [web/AGENTS.md](../web/AGENTS.md) (ChatGPT Solution Architect; Antigravity Database/Backend/Migrations/Infrastructure; Claude Code Frontend/Browser/Responsive/A11y/Independent Assessments; Product Owner approvals/tracker/Git).

## SCHOOL-FOUNDATION-004 — Configurable Academic Foundation & Historical Configuration (15 December 2026)

**Status:** Database & Backend implemented, disposable-verified, and persistently activated on `school_erp_dev` at revision `0028` (`0028_academic_foundation.py`, 15 December 2026, `SCHOOL-FOUNDATION-004-R2`; `school_erp_test` untouched at `0019`); Frontend deferred.

- **Board & Starter Template Separation (`SCH-010`):** `academic_board`, `academic_template`, and `academic_template_version` (`CBSE`, `CISCE`, `GSEB` starter templates) are product-seeded, non-certified starting points. Applying a template (`POST /academic-configs/from-template`) atomically clones levels, departments, streams, classes, and sections into a School-owned `school_academic_config` so School edits never affect templates or other Schools.
- **Versioned Historical Academic Configuration (`SCH-018`):** `school_academic_config` uses `(organization_id, school_id, config_code, version_number)` and half-open `[effective_from, effective_to)` dates (`effective_to IS NULL OR effective_to > effective_from`), plus `is_locked_for_history` (set when linked to an activated `academic_year` or archived). Overlapping `ACTIVE` versions of the same `config_code` lineage are refused while independent `config_code` lineages remain permitted; locked configs refuse both child edits and child additions; Schools clone to a new version (`source_config_id`) to rename/restructure future years while preserving historical labels.
- **Academic Years, Terms & Calendars (`SCH-011`):** `academic_year` and `academic_term` / `academic_calendar_entry` use closed calendar intervals (`ends_on >= starts_on`). A `DRAFT` planning year may omit `academic_config_id`, whereas an `ACTIVE` academic year requires an `ACTIVE` `school_academic_config` whose `[effective_from, effective_to)` covers `[year.starts_on, year.ends_on]` (and an `ACTIVE` year blocks archiving its linked config). Term/entry dates are bounded within their parent year/term under `FOR UPDATE` parent locks, dynamically inherit `school.timezone or organization.timezone`, Overlapping dates are governed by `SCH-POLICY-002` below (which replaces the earlier statement that overlapping planning years are not prohibited).
- **Departments & Configurable Hierarchy (`SCH-012`, `SCH-017`):** `academic_department` is School-owned and independent of class hierarchy; `academic_stream` and `academic_class` capture `department_name_snapshot` so renaming/deactivating a department never rewrites historical locked configurations. `academic_level` (cycle-checked self-FK), `academic_class`, `academic_stream` (optional), and `academic_section` enforce `(organization_id, school_id, config_id)` composite FKs, refuse inactive parent/unit selection on new links, and refuse disabling `allows_streams` when sections reference a stream.
- **Academic Permissions & Support Boundaries:** Added `academic.view`, `academic.manage`, and `academic_calendar.manage` (all School-applicable, granted only to `TENANT_SUPER_ADMIN` in `0028`; existing custom roles untouched; existing ordinary School Administrators require explicit grants). `SUPPORT_GRANTABLE` includes `academic.view` only (read-only; `academic.manage` and `academic_calendar.manage` excluded).

## SCHOOL-FOUNDATION-005 — Candidate School Foundation Completion (15 December 2026)

**Status: CANDIDATE IMPLEMENTATION. Not finally accepted, not activated.** *(Update, 15 December 2026, `SCHOOL-FOUNDATION-005-R1`: the `SCH-015` technical closure is accepted by the Technical Architect, as recorded in the migration-activation supplement below. Overall acceptance still waits on the capacity and calendar ownership checks. `0029` stays unactivated until the School Foundation milestone under `MIG-02`.)*

Antigravity reported the following for candidate migration `0029_school_foundation_completion.py`:
- Database: 5 additional tables (65 candidate tables) and 4 additional permissions (29 candidate permissions).
- Policies and settings: 6 starter policy definitions, typed School settings, versioned policies with precedence.
- Rules: approval policy rules and academic progression rules.
- School lifecycle and School administrative authorization enhancements.
- Verification:
  - `259/259` unit and structural tests.
  - `686/686` focused disposable MariaDB tests.
  - Populated `0028 -> 0029` rehearsal and downgrade safeguards verified.

These runs may overlap and must not be added together into a unique-test count. Persistent `school_erp_dev` remains at `0028`. *(Superseded: the original report marked `SCH-015` as PARTIAL. After `R1`, the `SCH-015` technical closure is accepted. School-level privacy-request ownership and permanent School closure remain separately deferred.)*

The design details in the module record ([SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md)) are **proposed engineering choices** until accepted. They are not approved product decisions.

**Outstanding acceptance checks (from `FOUNDATION-GAP-ASSESSMENT-001`).** These record concerns only. They do not authorize changes during documentation work.

**Capacity configuration ownership**

Potential overlap exists between the `school_setting` key `default_section_capacity`, `academic_section.capacity`, and future annual capacity plans (`SCH-026`). Recommended separation (PROPOSED):

| Item | Recommended role |
|---|---|
| `default_section_capacity` | Configuration default or form prefill only |
| `academic_section.capacity` | Structural planning information |
| Approved annual capacity plan | Authoritative operational admission-capacity value, if the Product Owner approves (`G-6`) |

Exact precedence and approval requirements remain pending.

**Working patterns and calendar configuration ownership**

Potential overlap exists between the `school_setting` keys `working_days`, `day_start_time` and `day_end_time`, the free-form `academic_year.calendar_settings_json` (`0028`), future working-pattern definitions and future School shifts (`SCH-027`). Recommended separation (PROPOSED):

| Item | Recommended role |
|---|---|
| School settings | Defaults |
| Working patterns | Effective-dated recurring schedules |
| Shifts | Operating time windows |
| Academic calendar entries | Date-specific exceptions |

Unvalidated free-form calendar configuration must not become a separate, competing authority.

Both ownership concerns must be resolved before the affected implementation is finally accepted.

## PRODUCT-SCOPE-REVISION-001 — Expanded Foundation Scope and Shared-Service Direction (15 December 2026)

**Approved Product Owner decisions:**
- **`PSR-01` (`G-1`, scope).** The Foundation MVP includes the five added Trust Foundation activities (`TRUST-015`–`TRUST-019`) and the fifteen added School Foundation activities (`SCH-021`–`SCH-035`), including governance registers and facilities management. That makes 19 Trust and 35 School activities, 54 in total. `TRUST-020`–`TRUST-022` are deferred. The authoritative inventory and functional scope are in [PRODUCT-SCOPE.md](PRODUCT-SCOPE.md#foundation-mvp-scope--revised-15-december-2026-product-scope-revision-001). Inclusion in scope does not approve every proposed implementation detail.
- **`PSR-02` (sequence).** School Foundation is completed and accepted first, then Trust Foundation. School and Trust feature assignments do not alternate. Frontend is a consolidated pass after the respective Database and Backend acceptance. See [IMPLEMENTATION-ROADMAP.md](IMPLEMENTATION-ROADMAP.md#foundation-development-sequence--revised-15-december-2026-product-scope-revision-001).
- **`PSR-03` (separate business acceptance).** Activity IDs that share infrastructure are not merged or deleted. These pairs keep separate business scope, evidence and completion status: `TRUST-016`/`SCH-028`, `TRUST-017`/`SCH-029`, `TRUST-019`/`SCH-030`, `SCH-031`/`STU-018`, `SCH-034`/`OPS-010`. Shared infrastructure completion, module-specific adoption and module-specific business acceptance are tracked as distinct states.
- **`PSR-04` (appointments versus authorization).** Institutional appointments (trustees, governing body members, office bearers, committee members) are institutional records. They never create, change or imply application roles, permissions or the governing-Principal designation (`role_assignment.is_governing_principal`, `DEC-02`). Decision `004-B-02` (job designations are not permission grants) applies.

**Proposed technical direction.** These are TECHNICAL ARCHITECT RECOMMENDATIONS, subject to detailed implementation review. They are not approved physical schemas.
1. **Institutional identity.** Extend the existing `organization` and `school` identity models. Use reusable, typed external-identifier records kept distinct from internal ERP identifiers. Create no duplicate institutional identity.
2. **Institutional appointments.** One common institutional body, designation and appointment architecture, supporting records owned by the Trust (organization) and by Schools. Appointments are effective-dated and their history is never deleted. They are independent of application authorization (`PSR-04`).
3. **Documents.** One reusable private document service, consistent with approved `004-E-02`: metadata in MariaDB, file bytes outside the database, backend authorization on every access. It preserves ownership, authorization, file integrity, versioning, verification, retention and audit. The Platform legal-document models (`legal_document`, `legal_document_version`) must **not** be repurposed as the customer document storage service.
4. **Branding.** One common versioned institutional branding architecture with Trust and School ownership and controlled inheritance. The branding version used by documents generated in future modules is preserved. VEENAKSHARA product branding (`BRD-001`) is unchanged.
5. **Academic configuration.** Extend the existing template, `school_academic_config` versioning and cloning infrastructure (`SCHOOL-FOUNDATION-004`) for subjects, mediums, Trust templates and rollover. No parallel cloning engine. Historical structures and tenant boundaries are preserved.
6. **Policies and settings.** Reuse the existing and candidate (`0029`) policy and settings architecture. No duplicate sources of truth (see the `SCHOOL-FOUNDATION-005` acceptance checks above).
7. **Facilities and capacity.** Extend the existing Campus ownership, School–Campus assignment and resource-specific delegation (`CampusAdministrator`, `campus.manage_shared`). Physical infrastructure is integrated with academic Campus associations and capacity planning.
8. **Numbering.** One reusable numbering infrastructure, consistent with approved `004-A-05` (separate School-scoped registers, transactional allocation, uniqueness, issued numbers never reused). Reset, gap and void rules are configured per scheme and never universally assumed.
9. **Readiness.** Calculated from the actual underlying configuration. No manually editable readiness flags that could contradict operational state.
10. **Import and export.** Reuse service-layer validation, authorization and audit. Never bypass service authorization by inserting directly into the database.

Security direction for all added activities:
- Ownership is enforced with tenant-aware composite keys.
- Workspace-context enforcement on School routes.
- `.view`-only behaviour for inactive Schools.
- Campus resource authority where it applies.
- New permissions are not added automatically to existing custom roles (see `G-4`).
- Support grants are read-only and never expose document bytes without explicit approval.
- Audit of every change.
- Personal data is minimized (see `G-5`).

**Pending Product Owner decisions.** Each item below has a technical recommendation but **no approved resolution**.

| ID | Subject | Technical recommendation (not approved) | Outstanding decision |
|---|---|---|---|
| `G-2` | Document storage | A private local filesystem outside the web root for development, behind a storage interface that does not depend on any provider | Approved development and pilot storage configuration; allowed file types; file-size limits; malware-scanning arrangements; production storage provider; production retention requirements |
| `G-3` | Branding reach | Institutional logos in relevant workspaces and generated documents, while VEENAKSHARA application branding is preserved | How far institution-specific application branding goes; permitted customer colour customization; Trust control over School branding overrides |
| `G-4` | Principal permissions | Make suitable new operational permissions available to future Principal role templates; never silently expand existing custom roles or ordinary QA account permissions | Exact default Principal permission treatment for new capabilities |
| `G-5` | Governance personal information | Store only necessary appointment information (names, designations, limited contact details); exclude individual government identification numbers | Final field-level data-minimization requirements |
| `G-6` | Capacity approval | The approved annual capacity plan becomes authoritative for future Admissions capacity checks; approval workflow applies only where a valid configured policy requires it | Final capacity precedence and approval requirements |
| `G-7` | Numbering | One reusable infrastructure for `SCH-031` and `STU-018`, with separate business acceptance | Number-format rules; reset rules; gap handling; void handling; applicable legal and financial numbering restrictions |

**Other open decisions, preserved and unresolved:**
- Governing Principal cardinality (`F-11`).
- School-level privacy-request ownership.
- Permanent School closure.
- Educational validation of the starter board templates.
- Actual mandatory regulatory document requirements.
- Validation of production legal policies.
- Commercial entitlement and pricing.
- Production infrastructure.

## PRODUCT-SCOPE-REVISION-001 supplement — Milestone-based persistent migration activation (15 December 2026)

**Approved Product Owner decisions:**
- **`MIG-01` (milestone-based activation).** Migration creation, disposable migration verification, technical acceptance and persistent activation are separate stages. Individual Alembic revisions are still created whenever schema changes require them, and every batch is still verified against disposable databases holding the complete applicable chain. Persistent activation is no longer required after each assignment. Individually verified candidate migrations accumulate and are activated together after major accepted milestones. Full procedure: [ENGINEERING-STANDARDS.md §6A](ENGINEERING-STANDARDS.md#6a-database-migration-lifecycle--milestone-based-persistent-activation-product-scope-revision-001-approved-15-december-2026).
- **`MIG-02` (School Foundation).** Persistent `school_erp_dev` stays at `0028`. Candidate `0029` and every later School Foundation migration stay unactivated until the **expanded School Foundation Database and Backend milestone** (Stage 6) is accepted. This covers `SCHOOL-FOUNDATION-005` and its acceptance follow-ups, `SCHOOL-FOUNDATION-006` to `SCHOOL-FOUNDATION-010`, and the independent assessment with any required remediation. Candidate migrations stay individual and traceable. Consolidated activation applies to the chain, not to how the files are created.
- **`MIG-03` (activation preconditions).** Before consolidated activation, all of the following are required:
  - An independent technical assessment.
  - Closure of confirmed actionable defects.
  - A rehearsal of the complete accumulated chain against representative populated data.
  - A verified persistent pre-migration backup, restored and checked on disposable infrastructure.
  - Explicit Product Owner approval.
  - Controlled sequential execution.
  - Verification of persistent database and authorization integrity.
  - A verified post-migration backup and restoration.

  MariaDB DDL is not assumed to roll back atomically across a chain. A controlled recovery procedure is mandatory.
- **`MIG-04` (candidate governance).**
  - A candidate migration that later candidates depend on is a stable dependency: corrections must consider downstream compatibility and be followed by complete-chain verification.
  - Activated migrations are never rewritten.
  - The application never runs against an incompatible persistent revision.
  - Earlier activation needs explicit Product Owner authorization for a genuine integration requirement.
  - Repository head, latest verified candidate, persistent revision, accepted scope and persistently activated scope are reported separately.
- **`MIG-05` (production baseline evaluation).** Before the first production release, evaluate a consolidated clean-installation baseline. This is an evaluation only; no migration file is consolidated or removed now. Any baseline must preserve schema equivalence, constraints, indexes, seed data, the permission catalogue, grants, migration traceability, upgrade paths and recovery compatibility.

**Superseded practice:** activating each assignment's migration on its own on `school_erp_dev` (for example `AUTHORITY-ALIGNMENT-001-R2`, `INDEPENDENT-AUTHORITY-REMEDIATION-001-R2`, `SCHOOL-FOUNDATION-004-R2`). Those activations remain valid historical records.

**`SCHOOL-FOUNDATION-005-R1` status update (15 December 2026).** The Technical Architect accepted the targeted `SCH-015` technical closure:
- The approved `SCH-015` administrative scope is implemented and verified.
- A defect in previously issued School workspace contexts is corrected: inactive Schools now restrict inherited mutating permissions in contexts issued before deactivation.

School-level privacy-request ownership and permanent School closure remain **separately deferred capabilities** with outstanding product and legal design requirements. They do not block `SCH-015` technical acceptance. The `SCHOOL-FOUNDATION-005` assignment as a whole is **not** finally accepted, because the capacity and calendar configuration ownership concerns (`RISK-SF-001`, `RISK-SF-002`) are still open.

## AUTHORIZATION-CLOCK — Trusted time for role assignments (16 December 2026)

**Approved by the Product Owner (16 December 2026):** design revision 2 with two safeguards (development mode must tolerate backward steps; backup restoration must not revive expired grants), and its implementation. **Not approved:** persistent activation of `0035`, or production release.
- Role-assignment start and end are judged by a verified time source and monotone stored marks, not the database clock.
- Without verified time, time-limited authority is not honoured.
- Product Owner-directed corrections after assessment: the administrator guard must not be bypassed by unknown state; `0035` must not be destructively downgraded.

Engineering choices within that (not separate product decisions): witness file and locking, `recover`/`reset` commands, seed from the newest assignment, refusal of downgrade once the marks leave their seed. Design record: `D:\School-ERP-Verification-Evidence\ASSIGNMENT-EXPIRY-CLOCK-DEFECT-001\DESIGN.md`; detail: [APPLICATION-SECURITY.md](APPLICATION-SECURITY.md) §15.

## SCHOOL-FOUNDATION — Implemented behaviour awaiting decision (16 December 2026, PROPOSED / OPEN)

The code behaves as below. **None of it is an approved product decision.**

| Ref | Current behaviour | Open question |
|---|---|---|
| L-1 | No default Principal permission bundle is applied | Which permissions; how granted (`F-46`, `G-4`) |
| L-2 | `0031` backfill assigns a person with only an ended School appointment to that School | Confirm before activation |
| L-3 | A School approval rule takes precedence over a Trust rule | Keep; "mandatory" Trust flag (needs a new revision); or refuse the School rule |
| L-4 | Backdated settings, policies, patterns and shifts are refused | Keep, or an audited initial-load path |
| L-5 | `0026` cannot be downgraded | Accept restore-from-backup |
| — | Draft-year calendar entries affect real dates; open-ended Campus patterns apply again after reassignment; retired subjects keep offerings | Confirm or change |

## MIG-EXCEPTION-0035 — Early activation of `0029`–`0035` on `school_erp_dev` (16 December 2026)

**Approved by the Product Owner, 16 December 2026** ("Approve with exception"), to this wording:

> Development-only exception: activate 0029–0035 on school_erp_dev before School Foundation acceptance. The unrechecked F1 correction, finding F4 and the known limitations are deferred to that acceptance. This is not acceptance or production approval.

- **Basis:** [ENGINEERING-STANDARDS.md](ENGINEERING-STANDARDS.md) §6A.2, genuine integration requirement: the committed code (`d30d033`) needs `0035`.
- **Departs from:** `MIG-02` (activation after the expanded School Foundation milestone) and §6A.4 items 1–2, for this activation only. `MIG-02` and `MIG-03` otherwise stand.
- **Deferred to acceptance:** independent re-check of the F1 correction, finding F4, and the known limitations in [SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md) §I. The open decisions L-1 to L-5 are **not** decided by this exception.
- **Consequence:** `0029`–`0035` are now activated migrations and are never rewritten; corrections need new revisions.

## GUJARAT-FIRST-IST — Initial market and institutional time zone (18 December 2026, APPROVED)

- **Decision (Product Owner):** the initial launch targets educational Trusts, Schools and students within Gujarat, India. The institutional business time zone is **Indian Standard Time (IST), IANA `Asia/Kolkata`, UTC+05:30**.
- **Consequences:** no international time-zone selection, no user-facing School time-zone configuration, no student-specific zone, and no routine timezone setup by Trust administrators or Principals in the MVP. Institutional-local business dates and times use `Asia/Kolkata` through the platform date helpers (no hard-coded offsets). UTC storage, audit and technical timestamps are unchanged. The existing backend and database timezone-capable design (nullable `schools.timezone`, mandatory `organizations.timezone`, `effective_timezone`) is **preserved** for future expansion; nothing is removed or migrated.
- **Not decided:** no address, location or tenant-eligibility restriction follows from this decision.
- **Enforcement:** server-side enforcement was open at first and is now decided and implemented under `DEC-IST-001` below.

## DEC-IST-001 — Server-side Indian Standard Time policy (18 December 2026, APPROVED, implemented under `SCH-POLICY-001`)

- The backend refuses to **newly set** any zone other than `Asia/Kolkata`: organization registration, standalone-School onboarding, and organization or School time-zone amendments (422). Creating a School under a non-IST organization is refused (409), because it would inherit that zone. Clearing a School override is refused when the inherited zone is not IST.
- Records that pre-date the policy are never migrated, amended or relabelled; unrelated amendments (including a request that repeats the stored zone) stay possible; correcting to IST uses the existing amendment operation.
- The rule lives in one place (`app/organizations/timezones.py`); columns, inheritance, IANA validation, UTC storage and audit semantics are unchanged; no migration.

## DEC-SCH-001 — School activation and deactivation are Trust-level (18 December 2026, APPROVED, implemented under `SCH-POLICY-001`)

- Changing a School's status needs `school.administer` held **organization-wide**: `POST …/schools/{id}/lifecycle`, and the `status` field of `PATCH …/schools/{id}`. A School-scoped assignment never suffices, and a School workspace carries no organization-wide permission.
- The Principal bundle is unchanged: the School-scoped `school.administer` still covers its other uses (including the School code) and `school.manage` the profile.
- In a standalone-School organization the same rule applies: an organization-level role is needed.

## SCH-POLICY-002 — Academic year overlap and effective year (18 December 2026, APPROVED by the Product Owner, implemented)

Scope is one School. A year archived straight from draft never took effect and is ignored.

- **Effective years:** no two years that are or have been in effect (`ACTIVE`, `CLOSED`, or archived after activation) may share a date in one School, whatever their academic configuration. Working-day resolution has no configuration dimension, so a second one would be ambiguous. Checked at activation and when an active year is amended.
- **Planning years:** two years may share dates only when each names a different academic configuration lineage (`config_code`; all its versions count as one). A year with no configuration cannot share dates with any year. Checked at creation, amendment and rollover.
- **Ranges** are inclusive; adjacent years are allowed; future non-overlapping years may be prepared.
- **Rollover:** the destination may not overlap its source year; preview reports `DESTINATION_YEAR_OVERLAP`.
- **Overlaps already on record** are not repaired. Such a year can still be renamed or moved to reduce the overlap, never to enlarge it.
- **Concurrency:** every write holds the School row lock and checks with a locking read. No schema change.

**Accepted limit (Product Owner, 18 December 2026):** one effective academic year per School on any date, for now. Two boards with their own calendars in effect on the same dates are not supported. Supporting them needs a configuration (or board) dimension in working-day, calendar and readiness resolution, and is a separate Product Owner decision.

## SCH-013 — Academic progression rule integrity (`SCH-FE-013-R1`, APPROVED 18 December 2026)

Authorised by the Product Owner sending the `SCH-FE-013-R1` assignment.

1. **Duplicates:** within one configuration, two rules with overlapping periods and the same source class and stream, outcome, destination class and stream, and criteria are refused, at creation and at activation. Name, default flag and approval mark do not make a rule different. Cancelled rules are ignored.
2. **Cycles:** activation is refused when the rule would complete a chain of promotion or alternative-pathway rules, all live on one date, that returns to its start through a change of class. Stay in Class, graduation and a stream change within one class are not cycles by themselves. A following rule must apply to any stream or to the stream the preceding rule names.
3. **Streams:** a source or destination stream needs a class that allows streams.
4. **Graduation:** no destination class or stream.
5. Rules stay immutable; no existing record is amended and no student is moved.

6. **`DEC-PROG-001` (APPROVED 18 December 2026, `SCH-FE-013-R2`):** for cycle detection, a rule naming no destination stream may be followed by a general rule or a rule for any stream of its destination class, when that class allows streams. This assigns no stream to any student.
7. **`DEC-PROG-002` (APPROVED 18 December 2026, `SCH-FE-013-R2`):** a class cannot stop allowing streams while a draft rule, or a rule in effect or to come, names one of its streams. Ended, retired and cancelled rules are kept unchanged and do not block. Nothing is retired or rewritten automatically.

## INT-D01 — Temporary Frontend coverage baseline for Student operations (19 December 2026, APPROVED, applied under `INT-09-A`)

- The uncovered-operation baseline rises temporarily from 122 to 284 by exactly the 162 operations listed in [INT-07-UNCOVERED-STUDENT-OPERATIONS.md](completed-work/INT-07-UNCOVERED-STUDENT-OPERATIONS.md).
- It records pending Student Frontend integration. It does not waive Backend verification, and the coverage guard is unchanged.
- The list shrinks during Student Frontend development: each entry is removed in the change that implements its client call.

## INT-D02 — Retirement of academic entities with active enrollments (19 December 2026, APPROVED, NOT IMPLEMENTED)

- An academic entity (year, class, section, stream, campus assignment) must not be retired where that would invalidate an active student enrollment or a necessary current academic association.
- Historical records and relationships are preserved.
- Today retirement does not check enrollments. A separate implementation assignment is required before Student Foundation acceptance.

## INT-D03 — Institutional time for Student records (19 December 2026, APPROVED, implementation pending)

- The approved IST institutional policy (`DEC-IST-001`) applies consistently. Existing timestamps are preserved.
- A historical non-IST configuration is corrected only through an explicit, controlled correction, never by silently altering historical data.
- Today Student history and reports use IST while School code uses the stored zone. A separate implementation assignment is required before Student Foundation acceptance.

## INT-D04 — Progression rule precedence (19 December 2026, APPROVED, NOT IMPLEMENTED)

- An explicitly applicable stream-specific rule is preferred, then the approved default rule.
- Unresolved ambiguity is rejected. The oldest rule is never silently selected.
- Today the oldest rule is the last fallback. A separate implementation assignment is required before Student Foundation acceptance.

## Development directories after integration acceptance (19 December 2026, APPROVED; configured by `INT-12`)

| Directory | Repository role | Branch | Claude account |
|---|---|---|---|
| `D:\School-ERP\Main` | Primary repository | `main` | Personal |
| `D:\School-ERP\Student` | Linked worktree | Dedicated feature branch | Second |

Both start from the accepted integrated baseline. There are no `Workstream-A` or `Workstream-B` directories, and no further ASUS synchronization. No directory is moved during `INT-09`. `INT-12` adds one MariaDB sandbox per workstream beside the authoritative database ([PARALLEL-WORKSTREAMS.md](PARALLEL-WORKSTREAMS.md)).

## LAPTOP-SWITCH-001 — single-stream development (20 December 2026, APPROVED by the Product Owner)

Supersedes "Development directories after integration acceptance" (`INT-12`) above and the identifier ranges of `PAR-003`.

1. Parallel development is discontinued. Active development happens on one laptop at a time, on `main`.
2. One authoritative persistent development database; testing uses disposable, isolated databases.
3. All new migrations follow one sequence from `0044`, regardless of module, each with the previous number as its only parent.
4. Historical migrations, including `0999`-`0989`, are preserved unchanged.
5. The Student branch and worktree are preserved for now.
6. The authoritative Excel tracker stays outside Git.

Enforcement: `backend/app/db/migration_graph.py`. Procedure: [PARALLEL-WORKSTREAMS.md](PARALLEL-WORKSTREAMS.md).

## DEC-COMP-001 to DEC-COMP-006 — School compliance closure (19 December 2026, APPROVED by the Product Owner; `SCH-FE-021-022-029-R1`)

1. **`DEC-COMP-001` Metadata correction:** authorized users correct School document details, with a mandatory reason, optimistic concurrency and an audit of old and new values. Files, versions and scan results are never changed.
2. **`DEC-COMP-002` Requirements:** compliance document requirements are configurable at Trust and School level, effective-dated and versioned by supersession. A School definition never weakens a mandatory Trust one (as `004-D-04`).
3. **`DEC-COMP-003` Reminders deferred:** no scheduler or message delivery in this release; the screens keep the server's expiry and renewal states. Delivery depends on the central job and notification framework (`OPS-003`).
4. **`DEC-COMP-004` Evidence removal:** an affiliation or requirement evidence association is ended, never deleted, with actor, time and reason.
5. **`DEC-COMP-005` Masking:** regulatory identifiers are masked selectively by sensitivity and authority. Public references (UDISE+, board, affiliation and recognition numbers) stay visible.
6. **`DEC-COMP-006` Responsible officer:** shown by name; no email address is required or exposed.

**`SCH-FE-021-022-029-R2` (19 December 2026, APPROVED by the Product Owner).** These supersede the implementation choices `R1` listed for review:

7. Candidate `0043` undergoes independent technical review before persistent activation.
8. **Verification reset:** title, category and classification, issuing authority, reference, issue, effective and expiry dates and conditions are material; renewal planning, responsible officer and retention are not. A reset happens only on a real change. Trust and School documents follow the same rule.
9. **Generic identifiers:** `OTHER_INSTITUTIONAL` is never public by default; an unclassified one is masked. `TAX_PAN`, `TAX_TAN` and `TAX_GSTIN` stay masked.
10. Retired and renewed affiliations are historical: no evidence is added or removed.
11. A person who may manage documents may see the names of eligible responsible officers in scope without member-list permission; no private contact information.
12. `document_requirement.manage` is granted by default to the Trust Super Administrator only, with no hardcoded role restriction.

No role-based access redesign is implied.

## DEV-RBAC-001 — QA Principal development access, Tier A granted and Tier B deferred (20 December 2026, APPROVED by the Product Owner)

For the Product Owner's functional acceptance, the development account `qa.principal` receives the 88 School-applicable permissions of Tier A (academic, Campus, branding, committees, numbering, policy, regulatory, documents and Student Management), through the existing audited role-management operation on the custom role *School Administrator*. `qa.trustee` is unchanged (all 124 permissions). Seven permissions are explicitly deferred:

| Permission | Deferred authority |
|---|---|
| `academic_capacity.approve` | Capacity approval |
| `approval_policy.manage` | Approval policy administration |
| `role.manage` | Role customization |
| `membership.manage` | Membership administration |
| `school.administer` | Elevated School administration |
| `student_government_id.reveal` | Unmasked government identifiers |
| `student_privacy.approve` | Student privacy-request approval |

These restrictions are **temporary development-account decisions** for the QA Principal (`qa.principal`, custom role *School Administrator*, role id 2). They are **not permanent product-wide role definitions** and do not say what a School Administrator or Principal should hold in production. All seven permissions must be explicitly reconsidered during the comprehensive RBAC initiative.

Applied and verified on 20 December 2026 (`FE-ACCESS-001-R1`): 9 to 97 permissions, none of the seven.

Scope and isolation are unchanged: the role stays School-scoped to *VEENAKSHARA QA School*; no Trust-only or Platform permission is granted; default role bundles and production definitions are untouched. Detail, counts and rollback: [DEV-ACCOUNT-ACCESS-PROPOSAL-2026-12-20.md](DEV-ACCOUNT-ACCESS-PROPOSAL-2026-12-20.md).

## DEC-SCH-027 — Working patterns, shifts and Campus reassignment (20 December 2026, APPROVED by the Product Owner; `SCH-FE-027-R1`)

1. **Reassignment (L-6).** A Campus working pattern applies only inside the School–Campus assignment it was set up under. A later assignment is a new period: the earlier pattern does not come back, and reusing the arrangement needs explicit configuration.
2. **Fallback.** Where no Campus pattern is eligible, the School-wide pattern applies, then the School's default working days.
3. **Shift overlap.** Shifts with different shift codes may cover the same hours.
4. **Overnight shifts** are deferred from the initial product scope.
5. **Past records.** The permissions for recording and voiding historical records are unchanged until the RBAC initiative.

**How decision 1 is implemented (no schema change).** Derived on read. A pattern's assignment is the active one of its Campus that holds the pattern's `effective_from` and was recorded no later than the pattern (`created_at`). It applies only to dates inside that assignment. Nothing stored is edited, so past dates resolve as before. Consequences:

- Back-to-back assignments are separate periods.
- An assignment cancelled and recorded again, including to correct a data-entry error, needs its working patterns configured again.
- A draft written before the assignment it now falls in was recorded is refused (`409`); it is withdrawn and created again.

**Extension — Campus shifts and assignment recreation (20 December 2026, APPROVED by the Product Owner; `SCH-FE-027-R2`).** Decision 1 applies to Campus shifts exactly as to Campus working patterns: neither carries into a later assignment, and recreating an assignment, even to correct a mistake, needs both configured again. Administrators are warned before ending or cancelling an assignment. School-wide records are unaffected and the existing fallbacks are unchanged.

- List responses of working patterns and shifts add `assignment_id`, `assignment_state`, `assignment_ends_on` and `superseded_by_reassignment`, all derived on read.
- Year rollover does not copy a Campus pattern, or count a Campus shift as reusable, unless that record's own assignment covers the destination.
- Readiness counts only records that apply today.

The Technical Architect approved (20 December 2026) both the rollover correction above and showing the assignment warning without counts to a caller who cannot read the School's academic setup.

## DEC-RBAC-CLOSURE-001 — Delegation, institutional association and governing Principal rules (22 December 2026, APPROVED by the Product Owner; implemented under `RBAC-DB-BE-REMEDIATION-001`)

PO-1 to PO-16 were approved with the closure assessment `RBAC-DB-BE-CLOSURE-ASSESSMENT-001`; PO-17 to PO-19 with the remediation assignment. No migration, permission code or role-template change. Implementation is developer-verified; independent acceptance is a separate assignment.

| ID | Decision |
|---|---|
| PO-1 | Creating temporary, continuing and scheduled delegations is restricted to authorized institutional access administrators. |
| PO-2 | Use existing scoped administrative permissions, including `role.assign`. No business-role names. |
| PO-3 | Administrative authority alone is not enough: independent ownership of the permission, ceilings, scope, protected restrictions, clock validity, separation of duties and anti-escalation all still apply. |
| PO-4 | Holding the underlying permission without administrative authority does not allow creating a delegation. |
| PO-5 | Revoking another person's delegation needs institutional access-management authority; holding the permission is insufficient. |
| PO-6 | The original grantor may revoke their own, subject to institutional, membership and lifecycle safeguards. |
| PO-7 | School-scoped recipients must belong to the School; Trust-wide delegation respects Trust membership and applicability. |
| PO-8 | School administrators do not inspect or manage unrelated Schools' access; relevant Trust-originated authority may be shown, minimized. |
| PO-9 | Admissions and Finance roles may be documented as configurable future-module references only: no permissions, records, templates or entitlements. |
| PO-10 | Sensitivity is reconciled against the catalogue, operation, data sensitivity and existing controls; Principal permissions unchanged. |
| PO-11 | No onward re-delegation; general delegation, acting authority and governed approval authority stay distinct. |
| PO-12 | Protected administration, independent approval, mandatory Trust precedence, last-administrator recovery and separation of duties are preserved. |
| PO-13 | Acting authority relates to the School's officially designated (governing) Principal, identified from the appointment relationship, never a role name or label. It is permission-specific and time-limited and does not transfer the Principal's permission set. |
| PO-14 | Revoking another's delegation uses appropriately scoped `role.assign`. `role.manage` stays for role definitions. No cross-institution revocation and no School-level revocation of Trust authority. |
| PO-15 | Trust membership or a Trust-wide assignment alone is not School membership. A School-scoped recipient needs a current School association. |
| PO-16 | An approver without access-administration authority may approve but not delegate; an access administrator without independent authority for the governed permission may not delegate it. |
| PO-17 | A School has no more than one distinct governing Principal in force at a time. History, scheduled appointments, replacement and one person serving several Schools are preserved. |
| PO-18 | Acting authority needs an in-force governing Principal of the School. The permission must be held independently by that Principal and by the authorized grantor, re-checked at every use. |
| PO-19 | A former School-associated grantor keeps no self-revocation privilege. An authorized access administrator may revoke. A delegation whose grantor lost association or authority ceases to have effect; history and audit are kept. |

**Consequences of the implementation, to be noted.**

1. **Supersedes `AC-017-07` behaviour, under PO-19.** "Continuing" means only that no expiry date is set; it is never unconditional or irrevocable. A continuing delegation no longer survives its grantor losing `role.assign`, the permission or the School association. It is not deleted; it reports `INEFFECTIVE`. A temporary delegation stays tied to the assignment it came from: it works again after a suspension or a denial is lifted, but not after that assignment or its permission grant is replaced. A continuing delegation does not work again when the grantor's standing returns (PO-20). Revoked and expired delegations never revive.
2. A grantor must hold both `role.assign` and the delegated permission independently, at grant and at each use. A Trust-level grantor needs no School assignment.
3. A School-scoped temporary delegation cannot outlast the grantor's time-limited administrative authority.
4. "School membership" is an in-force, active role assignment naming the School. There is no staff record independent of roles.
5. PO-17 is enforced in the service under the organization lock. The database has no constraint for it, so a direct database write can still create a contradiction; acting authority then fails closed.

### PO-20 — Continuing delegation reauthorization (22 December 2026, APPROVED by the Product Owner; implemented under `RBAC-PO20-IMPLEMENTATION-001`, developer-verified, independent acceptance pending)

**Policy.**
- **PO-20A, scope.** Continuing delegations only. Temporary, scheduled temporary and acting authority keep their existing authorization, expiry and source checks.
- **PO-20B, qualifying loss.** A continuing delegation must not revive after: the grantor loses independently effective `role.assign` or the delegated permission; required School membership is revoked, expires or is suspended; required Trust membership is revoked or suspended; the recipient loses required institutional membership; the grantor's account is suspended; the grantor is under emergency suspension. A new authorized grant is required.
- **PO-20C, reversible.** Recipient account suspension, a recipient `DENY` that removes no membership, School inactivity, a disabled approval policy and authorization-clock unavailability fail closed while they apply and end nothing. A qualifying loss during one of them still counts.
- **PO-20D, audit.** An identifiable user's change may name that actor. Manual revocation, automatic termination by an administrative change and historical loss are distinguished. No user is invented for a system event.
- **PO-20E, clock.** Uncertainty fails closed; an outage alone ends nothing; proven historical losses still count once time is verified.

**Relationship to `M1A-CLOSE-04`.** Suspension and resumption remains the rule for role assignments made on time-limited authority, support grants and temporary delegations. PO-20 is a narrower exception for continuing delegations only. No historical record is changed.

**Implementation (no migration).** `app/authz/delegation_lapse.py`.
- A change that removes authority ends the affected continuing delegations in its own transaction (`status` `REVOKED`, reason `Ended automatically (PO-20, ...)`, audit action `permission_delegation.<kind>.lapsed`). A manual revocation stays `.revoked`.
- Losses by time, account deactivation by administrative tooling, and past emergency suspensions are read from records that are never rewritten; the delegation reports `INEFFECTIVE` / `AUTHORITY_LAPSED` and nothing is written by a read.
- A role edit first records any past assignment gap, because role permissions are not versioned. While the clock is unverified, a role edit is refused if a gap may exist that cannot yet be proven.

**Limits.**
- Account deactivation has no user, so its delegations are not marked `REVOKED` and have no `lapsed` event; the account status audit record is the evidence.
- A past gap recorded by a role edit is stored under the editor's user id, because the schema requires one; the reason and event say it was historical.
- Account history is read from `platform_audit_event`. Any future retention process must keep `user_account.status_changed` records.
- A direct database write bypasses these rules.

## DEC-RBAC-CLOSURE-002 — Role create and copy return the saved role (23 December 2026, APPROVED by the Product Owner, F-2 of `RBAC-RESUME-001`)

A successful role create, template copy or role copy returns the saved role to its creator. No separate `role.view` is required for that response. Creation, copying, source-role access, institutional scope, protected governance and ceiling requirements are unchanged, and listing or inspecting roles still requires `role.view`. A copy response therefore shows the permissions copied into the new role. Developer-verified; independent acceptance pending.

## DEC-RBAC-014-R2 — Teaching assignments and teacher access (23 December 2026, APPROVED by the Product Owner; stage S1 implemented as a candidate)

1. Current-class viewing, historical School-wide read-only viewing and subject-specific marks writing are separate behaviours on the one RBAC foundation. No second authorization engine; no `ASSIGNED` grant status; no teacher role template. The independent RBAC assessment concluded "keep foundation, simplify experience".
2. An assignment records responsibility. It grants no permission; viewing is derived from it in a later stage, and marks writing will need both a permission and the matching subject assignment.
3. `teaching_assignment.manage`, held independently at the School, is sufficient to assign teachers; the assigner need not hold the viewing rights the teacher will receive. No self-assignment. The permission cannot be delegated.
4. Assignments are ended or cancelled, never deleted; they keep the teacher's name. Membership removal and School staff removal end live assignments; suspension does not.
5. A `CampusAdministrator`, temporary delegation or platform support grant cannot manage assignments.

**Stages S2 to S7 implemented as a candidate (23 December 2026).** Engineering choices made within the approved policy, for review: history needs a completed or current assignment since the start of the most recently ended academic year, so that neither a year change nor a gap between assignments cuts access; a record `DENY` refuses School-wide student operations for that person rather than partially filtering them; record exceptions use `role.manage`, the contact review uses `student_relationship.manage`, and staff work contacts use `teaching_assignment.manage`; no new permission code was added.

## DEC-RBAC-BE-CLOSURE-001 — Individual-permission delegation satisfies `RBAC-016` (23 December 2026, APPROVED by the Product Owner)

For `RBAC-016` ("delegate permitted additional roles or individual permissions"), delegating individual permissions is enough. Delegation of a whole role is not required and is not implemented. A time-limited role assignment remains a role assignment, not a delegation. No code, migration or permission change follows from this decision. It resolves the question left open in `RBAC-DB-CLOSURE-001` section 8.1.

## DEC-AUTH-034-ASSISTED-RECOVERY — Two-person administrator-assisted recovery (24 December 2026, APPROVED in principle by the Product Owner and Technical Architect; not implemented)

For an account with no verified email or mobile. Belongs to `AUTH-034`; subject to detailed security validation there.

1. The user starts the request on their own device and receives a secret that stays on it, and a short case number.
2. An authorized School or Trust administrator of that institution verifies identity in person and records an evidence reference.
3. A second, independent authority approves. Where a school has only one authorized administrator, this is an appropriately authorized Trust administrator or a platform security operator. Neither authority may be the account holder.
4. Only the device holding the secret can set the password: once, within a short window, under the normal password policy. All sessions, workspace tokens and recovery credentials are revoked.
5. Privileged, platform and multi-institution accounts need the additional platform safeguards.

Always required: institutional boundaries, separation of duties, fresh reauthentication by each acting authority, identity verification, single-use authorization and audit without usable secrets. No administrator sets a password, holds the recovery secret or impersonates the user.

**Open for `AUTH-034`:** permissions that allow initiating and approving, accepted identity evidence, expiry periods.

## DEC-AUTH-028-029-OPERATIONS — APPROVED 24 December 2026 (`AUTH-BATCH-002-R1`)

* Authentication alert thresholds are operational defaults; alerts inform operators and change no account.
* Authentication events without a reliable server-side institutional context are platform-level; they are not attributed to every institution the account belongs to.
* No durable queue for one-time codes. Durable delivery of account-security notices is an AUTH-032 requirement.
* Personal details of expired or cancelled registrations are removed after 30 days (legal review before production). Provisional seven-year audit retention is unchanged.
* Emergency session revocation stays an operator-host command and is audited.

Detail: [AUTHENTICATION-OPERATIONS.md](AUTHENTICATION-OPERATIONS.md).

## DEC-AUTH-PASS-001 — 24 December 2026 (implemented, developer-verified, not independently accepted)

1. A mobile invitation discloses nothing that identifies an institution, role or school until a fresh, session-bound code proves the invited number. The check does not use the code up; accepting does.
2. That step shares the `mobile-code` operation, so no further Frontend contract exception was needed.
3. Platform security operators may cancel any open assisted-recovery case; cancellation is the rejection state.
4. A protected administrator invitation may be sent again only by a Trust Super Administrator.

## DEC-AUTH-BATCH-003-R1 — 24 December 2026 (`AUTH-BATCH-003-R1`; implemented, developer-verified, not independently accepted)

Supersedes `DEC-AUTH-BATCH-003-PROPOSALS`, and the earlier rule that moved an SMS recovery request to email.

**Approved by the Product Owner and Technical Architect**

1. Assisted recovery: device-held secret; case valid at most 24 hours; password within 30 minutes of approval; two different independently authorized people; in-person identity check; attestation and a minimal reference only. Member management permissions alone do not authorize it.
2. One-time codes and links are not stored for retry; the user requests a replacement, which ends the earlier one.
3. Recovery uses the requested channel or none; mobile only when authorized.

**Implementation choices for review**

- Permission `account_recovery.manage`: system (Trust administrator) role by default, grantable to school roles, never delegated. A school holder covers only an account wholly inside their schools and not privileged.
- "Authorized" mobile recovery requires a continuity signal. None exists, so it is withheld for every account.
- With no channel named, recovery uses the verified email.
- Mobile invitations are limited to school-scope staff roles.
- Mail stays in MIME form, accepting a Sent Items copy under retention controls.

## DEC-RBAC-FE-CLOSURE-001 — RBAC final scope reconciliation (25 December 2026, APPROVED by the Product Owner; recorded under `RBAC-FE-FINAL-CLOSURE-001`)

These decisions say which module owns what remains. They change no code, permission, schema or security rule, and nothing transferred below is implemented. Original criterion texts are those of the Product Owner's tracker.

| Activity | Decision | Remains in RBAC scope | Transferred to |
|---|---|---|---|
| `RBAC-005` Designation separation | Designation integration belongs to the future Employee Management module | Job designations stay separate from authorization roles | Employee Management: "Changing an employee's designation does not automatically grant or revoke application permissions" is verified there, against real designations |
| `RBAC-014` Institution and record-level authorization | Examination, Attendance and Results integration is delivered and verified with those modules | Existing institutional, student, guardian, teaching and historical access controls; the approved teacher access policies (`DEC-RBAC-014-R2`) | Examinations, Attendance and Results modules: each enforces and verifies scope on its own records |
| `RBAC-016` Temporary delegation | Approved mechanisms are individual-permission delegation and time-limited role assignments; whole-role temporary delegation is not required (restates `DEC-RBAC-BE-CLOSURE-001`) | Duration, scope, revocation, overlap, authorization ceilings, audit | None |
| `RBAC-021` Authorization lifecycle | The dedicated staff-transfer workflow belongs to Employee Management | Suspension, restoration, removal, access invalidation, preserved history; institution-level membership suspension stays distinct from global account suspension | Employee Management: the transfer workflow integrates with these lifecycle controls; former institutional access does not follow the employee to another School |
| `RBAC-025` Subscription integration | Each future subscribable module integrates with the entitlement controls as part of its own acceptance | Existing entitlement enforcement and unavailable-module indicators | Each future subscribable module |
| `RBAC-028` Individual access interface | The phone icon rail redesign is a separate shared-shell usability activity | Existing responsive access management | Shared-shell usability activity (not yet numbered) |

"Employee Management" is the Product Owner's name for the future module; the product module table lists employee records under `MOD-10` HR Management.
