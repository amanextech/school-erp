# School ERP — Living Roadmap and Checkpoint Status

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

**Original planning baseline:** 2026-12-07. **Status refreshed:** 2026-12-14 (`PRE-COMMIT-DOCUMENTATION-RECONCILIATION-001` — `PLATFORM-AUDIT-REMEDIATION-001` & `FOUNDATION-REGRESSION-REMEDIATION-001` accepted for continued development at `0025`; awaiting Product Owner manual consolidated Git checkpoint, then remaining School Foundation implementation). Statuses are evidence-based; mark complete only after verified execution and Product Owner acceptance. Version updates are part of approved change requests.


## Implementation status

For current implementation, verification, and blocker status, see [docs/completed-work/PROJECT-STATUS.md](completed-work/PROJECT-STATUS.md). (Historical 10 December 2026 foundation checkpoint snapshots were superseded by the permanent engineering knowledge base under `docs/completed-work/`.)

## Roadmap Status — Following Checkpoint 003 Approval

### Completed or Established Foundations

| Checkpoint | Status | Evidence |
|---|---|---|
| 001 — Local development and Git | Established | Initial repository commit `d661d95`, backend and frontend project files and the previously documented Docker MariaDB development setup. |
| 002 — CI foundation | Established | PR #1 merge commit `0d21041` and tracked Fast CI and Full CI workflows. The prior checkpoint records six successful checks. This documentation review verified the local merge and workflows without rerunning CI or checking hosted run logs. |

See [CI/CD Foundation](CI-CD-FOUNDATION.md) for workflow details.

### Checkpoint 003 — Product Architecture

**Status: Approved**

Approved coverage:

- 003-A — Organization and Academic Structure
- 003-B — Roles, Permissions and Delegation
- 003-C — Admissions, Students and Fees
- 003-D — Rules and Automation
- 003-E — Database, Security and Privacy
- 003-F — Pilot and Release Qualification

The approval establishes the product and architectural requirements.

It does not establish that implementation is complete.

### Checkpoint 004 — Architecture Documentation and Technical Design

**Status: Checkpoint 003 documentation independently reviewed and governance aligned; Checkpoint 004 architectural direction approved (21/21 decisions) on 2026-12-07. Detailed technical specifications and feature implementation remain pending separate authorization.**

Objectives:

1. Consolidate approved architecture documentation (completed).
2. Complete independent documentation review and align root agent governance (completed).
3. Define MariaDB conceptual and logical entity relationships.
4. Define trust and school authorization boundaries.
5. Define student, admission, GR and enrollment relationships.
6. Define student fee obligations, payment allocation and audit relationships.
7. Define configuration, approval and automation contracts.
8. Define API boundaries between FastAPI and Next.js.
9. Review unresolved technical choices.
10. Obtain approval before feature implementation.

Technical design must not silently introduce new business policies.

### Checkpoint 004 — Approved Architecture Decision Register

**Status: 21/21 technical architecture decisions APPROVED on 2026-12-07; detailed specifications and implementation NOT YET COMPLETED.** Decision 004-A-01 was approved separately; all 20 remaining decisions were approved together. The current documents record them; no database schema or application feature was changed as part of the approval.

| Workstream | Approved decision IDs | Summary | Status |
|---|---|---|---|
| 004-A — Tenancy and core records | 004-A-01 through 004-A-05 | Shared MariaDB, many-to-many school/campus assignments, tenant-persistent student identity, historical enrollments and transactional numbering | Approved; detailed data model planned |
| 004-B — Access and audit | 004-B-01 through 004-B-04 | Backend permission enforcement, scoped configurable roles, central secure-cookie sessions (the privileged-MFA element was superseded by AUTH-SEC-004, 9 December 2026) and append-only audit | Approved; security specification planned |
| 004-C — Student fees | 004-C-01 through 004-C-04 | Authoritative fee ledger, separate payment allocation, immutable financial correction history and versioned obligations | Approved; transaction specification planned |
| 004-D — Policies and automation | 004-D-01 through 004-D-04 | Typed policy templates, shared approvals, durable MariaDB-backed Python jobs, regulation-first precedence | Approved; worker/rule contract planned |
| 004-E — Delivery and interfaces | 004-E-01 through 004-E-04 | Versioned REST/OpenAPI, off-database private files, ordered migrations and incremental pilot qualification | Approved; interface/deployment specification planned |

**Next design artifacts (not implementation authorization):**

1. MariaDB conceptual/logical ER model, including organization, school, campus assignments, student, admission, GR and enrollment; model tenant and school scopes explicitly.
2. Security design covering permission catalog, delegated roles, query authorization, central sessions, secure cookies, CSRF considerations and append-only audits (privileged MFA withdrawn by AUTH-SEC-004, 9 December 2026).
3. Student fee ledger, verified payments, allocations, policies, reversals/refunds and concurrency/numbering invariants.
4. Typed policy schema, rule precedence/effective dates, central approval contracts, durable job/event lifecycle and idempotent worker handling.
5. Versioned FastAPI REST/OpenAPI contracts, Next.js integration conventions and protected document access model.
6. Migration/recovery strategy and synthetic three-school acceptance tests before separately authorizing code changes.

**Still open:** Physical schema and migration library/ORM, detailed API schemas, GR/readmission legal interpretation, fee penalty legality, session implementation (MFA withdrawn by AUTH-SEC-004), job claim and retry mechanics, production hosting, private file storage provider and payment/messaging providers. These items are not silently approved.

## Current Development Sequence (Refreshed 14 December 2026)

1. **Existing foundation remediation — ACCEPTED FOR CONTINUED DEVELOPMENT:** Authentication, Trust, Legal/Privacy, Platform Administration (`PLAT-001`–`040`), `0025` database baseline, and all `FOUNDATION-REGRESSION-REMEDIATION-001` fixes are implemented and verified.
2. **Consolidated Git checkpoint — AWAITING PRODUCT OWNER MANUAL EXECUTION:** Product Owner reviews reconciled permanent documentation and manually creates the consolidated Git checkpoint on `main`.
3. **Remaining School Foundation implementation:** Campus creation HTTP APIs and UI, School–Campus assignment HTTP APIs and UI, Principal operational Campus updates, remaining School settings, academic years, academic levels and departments, classes, sections and streams, editable CBSE/CISCE/GSEB board templates, academic progression, and historical academic configuration preservation ([SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md)).
4. **Subsequent authorized Release 1 business modules:** `feature/admissions` (`MOD-01`), `feature/students` (`MOD-02`), and `feature/fees` (`MOD-03`), each branched from the accepted foundation baseline after authorization.
5. **Production qualification before customer release:** Real production owner provisioning, production email/SMS providers, production Turnstile keys, hosted GitHub Actions CI qualification, formal accessibility certification, and full release-milestone regression.

*(Historical sequencing below is preserved for traceability.)*

## Planned Implementation Sequence

All feature milestones are planned and require separate authorization.

### Revised foundation sequencing — FOUNDATION-CLOSURE-002 (Product Owner assignment, 10 December 2026)

Recorded as directed by the Product Owner's FOUNDATION-CLOSURE-002 assignment; it changes order only, not scope.

1. **Delivered — development scope recorded as accepted in FOUNDATION-CLOSURE-002-ACCEPT:** foundation closure — unified password sign-in, non-production capture-only delivery, real-browser acceptance, CLI owner activation with verified-email gate, end-to-end Trust journey (see `completed-work/MILESTONE-REGISTER.md`).
   - **BRAND-001 (10 December 2026):** VEENAKSHARA product branding applied to the existing web screens, metadata and documentation ([BRAND-GUIDELINES.md](BRAND-GUIDELINES.md)); frontend-only, no scope change; **accepted by the Product Owner on 10 December 2026**. Trademark, domain and tagline remain pending.
   - **SECURITY-FOUNDATION-001 (11 December 2026):** Cloudflare Turnstile on public authentication operations with server-side verification; API and page security headers with an enforced CSP; targeted SQL-injection, privilege and tenant/school-isolation verification; dependency and secret scans; future-module security requirements and future production Cloudflare posture documented ([APPLICATION-SECURITY.md](APPLICATION-SECURITY.md)). **Implemented and verified locally; Product Owner acceptance pending.** No production Cloudflare, hosting or domain change. The assignment identifies LEGAL-001 / PRIVACY-001 as dependent follow-on activities; their order relative to School Foundation is not changed here and each needs its own authorization.
   - **PRIVACY-LEGAL-001-BE (11 December 2026):** backend legal and privacy foundation (LEGAL-001, PRIVACY-001) — document registry, registration notices, consent, data-rights and grievance requests, migration `0021` ([PRIVACY-AND-DATA-PROTECTION.md](PRIVACY-AND-DATA-PROTECTION.md)). Frontend pending Antigravity; legal review pending; nothing published.
2. **Priority sequence set by the Product Owner (PRIVACY-LEGAL-001-BE assignment, 11 December 2026)**, each item separately authorized: Security Foundation (accepted) → GOV-001 (completed) → **LEGAL-001 and PRIVACY-001** (backend and database accepted; frontend, legal review, publication and enforcement pending) → DASHBOARD-001 → QA-SETUP-001 → DASHBOARD-002 → FOUNDATION-ACCEPTANCE → **School Foundation** (academic years, levels, classes, sections, streams, board templates) → **broader Platform Administration** (Control Center, `/api/v1/platform/*` read APIs, operator support-grant screen, module catalogue, packages, subscriptions, entitlement enforcement) → Release 1 business modules (MOD-01 Admissions Management, MOD-02 Student Management, MOD-03 Student Fee Management). Entitlement enforcement must be available before optional business-module customer acceptance; Git operations remain separately authorized.

### Long-term product catalogue — approved 10 December 2026

See the authoritative [Master Product Module Catalogue](PRODUCT-SCOPE.md#master-product-module-catalogue--approved-10-december-2026) for all product IDs and capability summaries. The five functional business catalogues are:

| Catalogue | IDs | Release scope |
|---|---|---|
| Student Administration & Finance | MOD-01–MOD-04 | MOD-01–03 Release 1; MOD-04 future |
| Academics & Learning | MOD-05–MOD-09 | Future |
| Human Resources | MOD-10–MOD-12 | Future |
| Campus Operations | MOD-13–MOD-15 | Future |
| Communication, Reporting & Intelligence | MOD-16–MOD-18 | Future comprehensive modules; essential MVP services remain in scope |

Track CORE-01–04, PLAT-01, CAP-01–15 and APP-01–03 using the same authoritative catalogue. APP-01 is web-first; APP-02 and APP-03 are deferred native interfaces. Future delivery order, dates and commercial package definitions are not yet approved. Student Management and Student Fee Management remain separate engineering workstreams but must be sold together. No implementation status is implied by catalogue inclusion.

### Milestone 1 — Shared Platform Foundations (foundation delivered; broader academic/student configuration still planned)

- Organization and school entities
- Authentication and session management
- Roles and permissions
- School-scoped authorization
- User invitations
- Audit foundation

### Milestone 2 — School Configuration and Approval Foundations

- Academic configuration
- Reusable policy configuration
- Approval request models
- Configurable authority limits
- Rule versioning
- Exception handling

### Milestone 3 — Admissions

- Configurable admission workflows
- Application records
- Offline examination recording
- Automatic examination outcomes
- Admission approvals
- Admission confirmation
- Automatic student creation

### Milestone 4 — Student Management

- Student records
- School Admission Numbers
- GR Numbers and General Register
- Academic enrollments
- Bulk imports
- Transfers
- Promotions
- Withdrawals and LC/TC
- Readmissions

### Milestone 5 — Student Fee Management

- Fee structures
- Fee heads
- Instalments
- Concessions
- Late fees
- Payment collection
- Receipts
- Partial payment allocation
- Refunds and reversals
- Student fee ledger
- Opening balances

### Milestone 6 — Automation, Reporting and Pilot Qualification

- Background automation
- Notification processing
- Responsive approval inbox
- Fee reminders
- Dashboards
- Report exports
- Scheduled reports
- Pilot data generation
- Integration verification
- Regression testing
- Release readiness

Milestone ordering may be refined during technical design to reflect engineering dependencies without changing approved product scope.

## Pilot Qualification

The Release 1 pilot shall exercise at least three differently configured fictional school environments.

Planning distribution:

| Pilot School | Board Template | Approximate Students |
|---|---|---|
| School A | GSEB | 1,200 |
| School B | CBSE | 1,000 |
| School C | CISCE | 800 |

Total: approximately 3,000 fictional students.

Include:

- Different academic structures
- Distinct trustee and principal permissions
- Admission applications
- Offline entrance examinations
- Configurable passing thresholds
- Authorized admission overrides
- GR Number generation
- Student transfers
- Bulk promotions
- Readmissions
- Fee concessions
- Partial payments
- Penalties
- Refunds
- Payment reversals
- Opening balances
- Mobile-responsive approvals
- Scheduled reports
- Automation retries and failures
- Teacher/accountant and multi-school principal scope, cross-tenant denials, and secure access to reports and documents
- Admission conversion without duplicate data entry, exact policy version traceability, and notification provider failures

No real student or guardian information is required for the pilot dataset.

Real communication channels must not accidentally contact actual families from synthetic pilot workflows.

## Release Readiness Gates

Before production go-live, verify:

1. Approved Release 1 functionality passes acceptance tests.
2. Student and financial records retain historical integrity.
3. Tenant and school access boundaries are enforced.
4. Privileged operations are properly authorized and audited.
5. GR and Admission Number generation prevents duplicates.
6. Financial calculations and corrections behave correctly.
7. Automation retries do not duplicate financial or student records.
8. Payment confirmation is verified.
9. Private documents cannot be accessed by unauthorized users.
10. Data migration and recovery procedures are tested.
11. Backups and restoration are verified.
12. Applicable regulatory and data-protection requirements are reviewed.
13. Mobile-responsive approval journeys are validated.
14. Pilot acceptance is documented.
15. The Product Owner explicitly authorizes production release.

Architecture approval and test completion do not independently authorize production deployment.

## Collaboration and acceptance workflow — APPROVED

**Agent Responsibilities — Approved Working Arrangement**

> **Superseded by GOV-002 (11 December 2026, `EOD-CHECKPOINT-004`):** Antigravity is the sole implementation agent for frontend and backend; ChatGPT remains Solution Architect; Claude is no longer part of the normal implementation workflow. See root `AGENTS.md`. The entries below are kept as the historical record.

*Assignments are made per task by the Product Owner and are not permanent; the entries below record the arrangement at 9 December 2026 and do not restrict future agent choices (see root `AGENTS.md`).*

- **Claude (Claude Code / Claude Desktop):** Python/FastAPI backend development, MariaDB integration, database migrations, backend services, API implementation, backend tests and PDF/document-generation functionality when assigned; and, by explicit task assignment (FRONTEND-FOUNDATION-001, FOUNDATION-CLOSURE-001), the Next.js frontend foundation and its verification.
- **Antigravity:** previously assigned the Next.js/React/TypeScript frontend, responsive web interfaces, frontend integrations and frontend tests; may be assigned again. Future Android/iOS frontend work may be assigned after mobile development is separately authorized.
- **Shared responsibility:** Every assigned agent must read and follow `AGENTS.md` and all relevant architecture/governance documents before every assigned task.
- **Interface coordination:** Backend API contracts and frontend integration expectations must be documented and agreed before dependent implementation work.
- **Git restrictions:** No agent may stage, commit, push, merge, switch branches or otherwise modify Git repository state without explicit Product Owner authorization.
- **Implementation control:** No application feature implementation is authorized merely by Checkpoint 003 architecture approval.

- Review → controlled implementation on approved `feature/*` branch → local checks → Product Owner authorizes Git commit/push → GitHub Fast CI → Full CI via PR → explicit Product Owner merge authorization → synchronize local `main`.
- No Git modifications or production deployments by agents without explicit approval. PowerShell with GitHub CLI is the default for checking CI and PR status.
- Documentation changes follow approved decisions and accompany corresponding implementation changes; they are not independently approved through an agent.

## Update protocol
When the Product Owner approves a decision: record it in `docs/ARCHITECTURE-DECISIONS.md` or `docs/PRODUCT-SCOPE.md`, update the automation charter if behavior changes, and only then adjust roadmap status after verifying implementation evidence. Preserve prior decision history in Git; never mark planned features as delivered.

## Deferred scope and open dependencies

See [deferred functionality](PRODUCT-SCOPE.md#explicitly-deferred-functionality) and the [open decision register](ARCHITECTURE-DECISIONS.md#open-technical-and-external-decisions). Messaging and payment provider rollout follows F04. Production authorization follows F06.

---

## Checkpoint 004-F — Dependency-aware delivery gate (approved scope; proposed engineering ordering)

The approved Release 1 modules remain **Admissions, Student Management and Student Fees**, with shared foundation. The original milestone labels remain historical references until an implementation-sequence update is separately accepted. Do not claim a renamed milestone is already complete.

**Delivery dependencies to honor before claiming end-to-end acceptance:** (1) tenant/school + role/audit foundation; (2) auth/session security; (3) academic configuration and required shared approval/document/automation primitives; (4) applicant identity, school/student matching, admission/GR register rules, initial enrollment, and pre-admission payment ownership; (5) complete staff-operated admission journey including an optional offline exam, approval, verified payment where configured, confirmation and immutable documents; (6) remaining student and fee journeys; (7) three-school synthetic pilot and release qualification. The capabilities may be delivered in thin vertical slices; these are dependencies, **not automatic replacement of existing numbered milestones**.

**Gate ownership:** M1A requires explicit role scope, platform versus tenant audit, default-deny tenant data access, toolchain/migration conventions and test design. M1B requires invitation/account linking, session/context switching (MFA withdrawn by AUTH-SEC-004), CSRF and tenant-safe frontend caching. Admission payment linkage, GR, fee ledger, refunds, and jobs must be closed before their relevant journeys. No DDL, code, CI YAML modifications, Git writes or deployment are authorized by these clarifications.

**Approved decisions added:** 004-F-01–004-F-08; total documented approved decisions becomes 102.
