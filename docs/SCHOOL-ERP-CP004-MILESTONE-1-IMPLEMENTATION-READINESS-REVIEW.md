# School Management ERP — Milestone 1 Database Implementation Readiness Review

**Document ID:** SCHOOL-ERP-CP004-M1-READINESS-R1
**Date:** 7 December 2026
**Status:** **REVIEW COMPLETE — CONDITIONAL / NOT AUTHORIZED FOR IMPLEMENTATION**
**Scope:** Minimum Organization, School, Campus, Membership, Role and Access-Control foundation
**Basis inspected:** `SCHOOL-ERP-CP004-ENTITY-DICTIONARY-AND-RELATIONSHIP-MATRIX.md` (the 74-candidate detailed design); `SCHOOL-ERP-CP004-LOGICAL-DATABASE-BLUEPRINT.md`; approved Checkpoints 003 and 004 as represented in the supplied project documentation.
**Authority:** The 21 Checkpoint 004 decisions and earlier Checkpoint 003 requirements remain approved. All physical schema choices in this document are **recommendations**, not newly approved decisions.
**Execution restriction:** No DDL, migrations, application code, database commands, Git writes or deployments are authorized by this review.

---

## 1. Review verdict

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

## 2. Review findings that should be addressed in the existing specifications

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

## 3. Proposed Milestone 1 scope — a smaller, testable foundation

### 3.1 Slice M1A: Organization, schools, campuses and authorization structure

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

### 3.2 Slice M1B: Secure account operation and administrative onboarding

| Proposed candidate table | Why needed | Dependency |
|---|---|---|
| `user_invitation` | Controlled, expiring institution invitations | Inviter rights, role/scope verification, single-use token design |
| `auth_session` | Central server-managed login/session | Security-reviewed auth strategy, cookie and CSRF contract |
| `mfa_factor` | Privileged MFA | Factor choice, enrollment, recovery, encryption/key custody |
| `security_event` | Authentication/denial/security reporting | Visibility boundaries for platform vs tenant and data minimization |

**Planning count:** 4 additional candidates. These are **not approved for implementation** until G09 is resolved. Additional tables for MFA challenges or recovery may become necessary after the authentication threat-model review.

### 3.3 Not in Milestone 1

Defer actual `student`, `guardian`, admission, GR, numbering registries, academic enrollments, fee obligations, fee ledger, payment, refunds, policy/approval engine, background jobs, notification, document storage and reporting implementations. They remain approved as *product capabilities*, but their schema must be designed and released in dependent milestones.

Academic `academic_year`, `academic_level`, `class_unit`, `section_unit` are also deferred from the **minimum access-control foundation** unless the approved first milestone specifically includes setup screens for academic configuration; their relationships should still be planned, not built prematurely.

## 4. Proposed minimum relationships and integrity rules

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

### Suggested database keys for design review (NOT executable DDL)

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

## 5. Security and access acceptance examples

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

## 6. Actual blockers before authorizing Milestone 1 implementation

### Must resolve before the FIRST migration

**G11 — Database library and migration framework.** Select the Python/MariaDB DB access approach and versioned migration tool; verify MariaDB 11.8 compatibility; demonstrate idempotent upgrade, failed migration handling, backup/recovery expectations and local disposable-database rehearsal. This is a consequential technical-design approval, not an invitation for agents to pick arbitrarily.

**G15 (relevant subset) — Tenant-safe relationship enforcement.** For the M1 tables, choose and test composite foreign-key construction or an equivalent *demonstrably enforceable* strategy. Generic polymorphic document/approval subject links can remain deferred because they are not part of M1.

**M1-specific permission-scope clarification.** Decide whether role assignments are repeated per school, and how a tenant-wide assignment is explicitly represented. Recommend repeated school-scoped assignments plus an explicit `scope_type`/separate tenant-wide authorization indicator; never use `school_id=NULL` alone as a grant.

**M1-specific bootstrap clarification.** Define the authorized first platform administrator and initial customer trustee invitation path, with no default passwords or unrestricted secret backdoor. Approve a safe bootstrap process before account provisioning.

### Must resolve before LOGIN / INVITATION / MFA implementation

**G09 — Authentication security model.** Choose session and credential implementation, MFA factor(s), enrollment/recovery, HTTPS cookie settings, CSRF protection, password-reset strategy if used, privilege-change session invalidation, rate limiting, user-account uniqueness normalization, and separation of platform versus tenant identities. Obtain architecture/security approval.

### Can wait until later milestones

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

## 7. Proposed sequence after this review

1. **Accept this review as a technical planning baseline.** Do not mistake the proposed table slice for approved DDL.
2. **Make the four foundational technical choices:** migration tool (G11), tenant-safe FKs (M1 subset G15), role scope semantics, and secure tenant bootstrap. Include G09 before login work.
3. **Specify M1 schema and API acceptance as a narrowly scoped implementation ticket** referencing existing governing documents and this review; no 74-table migration.
4. **Product Owner authorizes Claude explicitly** to create only the approved local schema/migrations and tests, with no Git writes unless separately authorized.
5. **Run tenant isolation, FK integrity, concurrency and migration/recovery tests in the authorized local environment.** Keep synthetic-only data.
6. **Antigravity builds approved setup/frontend screens against agreed API contracts**, only when the respective endpoints and authorization requirements are defined.
7. Return verification evidence to the Product Owner before expanding to Admissions/GR and finance migrations.

## 8. Definition of Ready for the first backend ticket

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

## 9. Final review disposition

**Approved product/architecture directions preserved:** Checkpoint 003 and all 21 Checkpoint 004 decisions.
**Existing 74-candidate entity dictionary:** Keep as proposed reference; no blanket implementation approval.
**Recommended initial scope:** 11 M1A candidates plus up to 4 M1B candidates following security design; not 74 tables.
**Current implementation readiness:** **NOT READY**, pending the short list of foundational technical decisions above.
**Next activity:** Review and approve the minimum Milestone 1 physical design decisions, then issue a strictly scoped Claude implementation prompt.
**Actions taken in preparing this document:** Offline review and new Markdown deliverable only. No local application repository, MariaDB server, Git history or hosted environment has been modified.

---

## 10. Post-independent-review M1A/M1B gate alignment (Checkpoint 004-F)

**Approved product choices:** 004-F-01–004-F-08; 102 total approved decisions across the register. This document is an implementation *readiness assessment*, not authorization for code, schema, Git or CI edits. The earlier M1A 11-table/M1B 4-table counts remain indicative, not fixed requirements.

### Must resolve **before M1A DDL** (Recommended Technical Baseline — Pending PO Acceptance)
1. **Database access & migrations (`G11`):** Recommended: **SQLAlchemy 2.x + Alembic + PyMySQL** (initially synchronous) on Python 3.13 / MariaDB 11.8.10; `BIGINT UNSIGNED` surrogate PKs, `DATETIME(6)` UTC, `utf8mb4_unicode_ci`, service-owned transactions, separate `migrator` (DDL) vs `app` (DML) DB privileges, and forward-fix + backup recovery. Must be verified against local Docker MariaDB 11.8.10.
2. **Roles & scope (`004-F-01`):** Recommended: single `role_assignment` with `scope_type` (`TENANT` | `SCHOOL`) + `CHECK` constraint, `role_permission` as sole permission source (no `is_super_admin` bypass), assigner delegation ceilings, no self-elevation, and last-active-Super-Admin protection.
3. **Platform Owner, support & bootstrap (`004-F-02`):** Recommended: separate `platform_operator` / `platform_role_assignment` (zero default tenant access), `support_access_grant` (customer-authorized, scoped, reasoned, expiring, revocable, audited), and credential-free CLI/single-use token bootstrap.
4. **Platform vs tenant audit (`004-B-04`):** Recommended **Option A**: separate `platform_audit_event` / `platform_security_event` from tenant `audit_event` / `security_event` (`organization_id NOT NULL`); `app` DB role restricted to `INSERT`/`SELECT` on audit tables; consequential mutations roll back if audit write fails.
5. **Tenant-safe isolation (`G15` M1A subset):** Recommended: composite keys `(organization_id, id)` and `(organization_id, school_id, id)` in MariaDB + mandatory server-side `AuthContext` in repositories (fail closed when missing). Verify composite FK behavior on MariaDB 11.8.10.
6. **Minimum API conventions (`004-E-01`):** Recommended: `/api/v1` OpenAPI 3.1 contract, explicit server-validated org/school context, standard error envelope (`400`/`422`, `401`, `403`, `404`, `409`), bounded `limit`/`offset` pagination, `Idempotency-Key` on retryable mutations, and ISO-8601 UTC timestamps.

### Must resolve **before M1B auth/UI**
Secure global account/invite linking consent, authentication reset and MFA recovery, trustee/admin step-up enforcement, CSRF/cookie topology, tenant context switching and session revocation (`G09`). Prevent cross-user/tenant caching and prefetch leakage in authenticated Next.js pages; test with two tenants and changing roles.

### Milestone 1A Acceptance Contract (Future Implementation Gate — Do Not Execute Now)
- **Database & migrations:** Clean install and repeated Alembic execution succeed on MariaDB 11.8.10; `migrator` vs `app` DB privileges verified; failure/recovery rehearsal documented.
- **Tenant isolation:** Cross-tenant FKs rejected by MariaDB; unauthorized cross-school queries denied; missing `AuthContext` fails closed; negative isolation tests pass.
- **Roles & platform safety:** School-scoped roles cannot become tenant-wide; self-elevation and above-ceiling grants denied; last-active-Super-Admin protected; platform identities have zero default tenant access; support grants enforce scope and expiry.
- **Audit & engineering:** Platform and tenant audits isolated; `app` DB role cannot `UPDATE`/`DELETE` audit rows; `pytest` + MariaDB integration tests pass; CI covers `backend/` and `database/` with MariaDB 11.8; zero unauthorized Git writes.

### Deferred without blocking M1A
Staff-operated Admissions (004-F-03), lawful school-configurable application-fee disposition (004-F-04), masked cross-school student linking (004-F-05), action-specific approval fallback (004-F-06), optional campus placement (004-F-07) and cumulative concessions (004-F-08) must be honored before their respective modules. No approval of physical finance tables or payment provider is implied.

## 11. M1A qualification evidence (Foundation 2C, 7 December 2026)

The §10 acceptance contract, checked locally on MariaDB 11.8.10: clean and repeated migration; separate migrator, application and authority accounts; cross-tenant and cross-school denial; ceiling, self-elevation and last-administrator guards; support scope and expiry; tenant and platform audit kept apart and append-only to application accounts; backup, restore and restart. Decisions: `M1A-PO-01`–`05` in the architecture register.

Not covered: hosted CI (needs Git authorization), the `database/` trigger path (no such directory; migrations are in `backend/`), HTTP exposure (none exists), and anything in M1B. This is not Product Owner acceptance of M1A and not production readiness.

## 12. M1A closure and M1B-01 handover (8 December 2026)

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
