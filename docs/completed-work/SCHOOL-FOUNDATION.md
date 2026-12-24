# School Foundation — Implementation Record

## A. Module Overview
- **Purpose:** Standalone-school onboarding, Trust-linked schools, physical campuses, dated school–campus assignments, and school-scoped authorization (`003-A-02`–`05`, `004-A-02`, `004-F`).
- **Scope Boundary (revised 15 December 2026, `PRODUCT-SCOPE-REVISION-001`):** School Foundation has **35 MVP activities**:
  - `SCH-001`–`SCH-020`: the original activities.
  - `SCH-021`–`SCH-035`: added and approved. They are profile, affiliation, medium, subjects, facilities, capacity, working patterns, committees, compliance documents, branding, numbering, rollover, readiness, bulk import/export and multi-Campus associations.

  The authoritative functional scope is [PRODUCT-SCOPE.md — Foundation MVP Scope](../PRODUCT-SCOPE.md#foundation-mvp-scope--revised-15-december-2026-product-scope-revision-001). The approved sequence puts School Foundation first ([IMPLEMENTATION-ROADMAP.md](../IMPLEMENTATION-ROADMAP.md#foundation-development-sequence--revised-15-december-2026-product-scope-revision-001)). *(Superseded statement, 14 December: "academic hierarchies are approved future scope not yet implemented". These are now implemented through `0028`.)*

## A1. Position on 16 December 2026

Four states are reported separately and none implies another.

| State | School Foundation today |
|---|---|
| **Implemented** | Database and Backend for `SCH-001`–`SCH-035` (saved tracker, read-only check 17 December 2026: Backend `35`/35 Completed, including `SCH-014`, `SCH-024`, `SCH-027`; Frontend `4`/35). Migrations `0029`–`0036` are activated on the development database. Backend for `SCH-014` and `SCH-027` accepted by the Product Owner (17 December 2026). |
| **Verified** | On disposable MariaDB only. The last full Backend suite (`2,041` passed) predates later changes; later changes were verified by focused selections (§H). |
| **Persistently activated** | Through **`0036`** for School Foundation on `school_erp_dev` (`0037`–`0041` are Trust Foundation; the database is at `0041`) (`0035` on 16 December 2026 under `MIG-EXCEPTION-0035`; `0036` on 17 December 2026 with Product Owner approval; see [INFRASTRUCTURE-AND-DATABASE.md](INFRASTRUCTURE-AND-DATABASE.md)). |
| **Accepted** | As before (`SCH-015` `R1` technical closure). The residual remediation, the `SCH-015`/`024`/`027` corrections, the authorization clock and the two `0035` corrections await acceptance. **17 December 2026:** the Product Owner accepted `SCH-014`/`SCH-027` and recorded closure of the School Foundation **Database and Backend milestone** (see §H3), with the risks below retained. |
| **Production ready** | **No.** See §I. |

Git: `d30d033` (committed and pushed, 16 December) contains this work. The `Migration state` column below names the revision that introduced each capability; all are now applied to `school_erp_dev`.

## A2. Tracker status of the 35 activities (read-only, 16 December 2026)

`C` = Completed, `P` = Pending, as the Product Owner's workbook reads today. The workbook was **not** modified. Totals: **Database 35/35, Backend 32/35, Frontend 4/35** (71 of 105). A tracker "Completed" is neither acceptance nor persistent activation.

| Activity | Name | DB | BE | FE | Migration state and open points | Recommended tracker change |
|---|---|---|---|---|---|---|
| SCH-001 | Schools under a Trust | C | C | C | Persistent 0028 | None |
| SCH-002 | School registration and setup | C | C | P (`SCH-FE-002-004-019` implemented and verified 18 Dec 2026; PO acceptance and tracker update pending) | Persistent 0028 | None |
| SCH-003 | School profile and contact details | C | C | C | Persistent 0028 | None |
| SCH-004 | School activation/deactivation | C | C | P (`SCH-FE-002-004-019` implemented and verified 18 Dec 2026; PO acceptance and tracker update pending) | Lifecycle candidate 0029; inactive-School enforcement verified | None |
| SCH-005 | School Admin management | C | C | C | Persistent 0028 | None |
| SCH-006 | Principal management permissions | C | C | C | Principal default permissions undecided (F-46 / L-1) | None |
| SCH-007 | Campus records | C | C | P (`SCH-FE-007` implemented and verified 18 Dec 2026; Product Owner acceptance and tracker update pending) | 0026 | None |
| SCH-008 | School–Campus assignments | C | C | P (`SCH-FE-008-009-016` implemented and verified 18 Dec 2026; PO acceptance and tracker update pending) | 0026–0028 | None |
| SCH-009 | Campus assignment management APIs | C | C | P (`SCH-FE-008-009-016` implemented and verified 18 Dec 2026; PO acceptance and tracker update pending) | 0026–0028 | None |
| SCH-010 | Academic board selection and templates | C | C | P | 0028 | None |
| SCH-011 | Academic years and calendars | C | C | P | 0028; draft-year calendar entries: decision open | None |
| SCH-012 | Academic levels, classes, sections and streams | C | C | P | 0028 | None |
| SCH-013 | Class progression and promotion rules | C | C | P | Candidate 0029 | None |
| SCH-014 | School-specific approval policies and settings | C | C | C | Candidates 0029, 0036; L-3 closed (mandatory Trust rules, 004-D-04); `SCHOOL-REGRESSION-001` (20 Dec 2026): typed `planned_capacity` thresholds (`GT`/`GTE`/`LT`/`LTE`/`BETWEEN`), overlap refusal, preview metric, and audit evidence verified (`1,370/1,370` BE `8b1cabb6`, `1,106/1,106` Vitest, `6/6` E2E `7d057e77`) | **Accepted as Completed by the Product Owner (24 December 2026)** after Full CI #7 (run `51575368088`: 3,034 Backend database tests and 1,157 Frontend tests passed) and Recovery CI #3 (run `51575373296`) both succeeded on attempt 1 on commit `fb962a4`; `RISK-SF-010` closed. Tracker: record `SCH-014` Frontend and overall as Completed |
| SCH-015 | School data access & administrative workflows | C | C | P | Boundary remediation verified (SCH-015/F-33); acceptance of that pass pending | None |
| SCH-016 | Historic school–campus assignment lifecycle | C | C | P (`SCH-FE-008-009-016` implemented and verified 18 Dec 2026; PO acceptance and tracker update pending) | 0026–0028 | None |
| SCH-017 | School departments, streams and editable academic units | C | C | P | 0028; hierarchy guards added (SCH-024/F-31) | None |
| SCH-018 | Academic configuration history and effective dates | C | C | P | 0028 | None |
| SCH-019 | School timezone and local calendar settings | C | C | P (`SCH-FE-002-004-019` implemented and verified 18 Dec 2026; PO acceptance and tracker update pending) | 0026–0028; L-4 | None |
| SCH-020 | School policies and legally scoped precedence | C | C | P | Candidate 0029; L-4; RISK-SF-001/002 | None |
| SCH-021 | School Statutory & Regulatory Profile | C | C | P | Candidate 0030 | None |
| SCH-022 | Board Affiliation & Recognition History | C | C | P | Candidate 0030 | None |
| SCH-023 | Medium of Instruction & Language Configuration | C | C | P | Candidate 0032 | None |
| SCH-024 | Subject Master & Curriculum Configuration | C | P | P | Candidate 0032; F-31 correction verified | Backend: tracker shows Completed (read-only check, 17 December 2026); historical note follows |
| SCH-025 | Campus Buildings, Rooms & Facilities Management | C | C | P | Candidate 0033 | None |
| SCH-026 | Academic Capacity & Seat Planning | C | C | P | Candidate 0033; RISK-SF-001, G-6 | None |
| SCH-027 | School Working Patterns, Shifts & Calendar Configuration | C | P | P | Candidates 0032, 0036; L-4 and draft-year question closed; RISK-SF-002 reconciled | Backend: tracker shows Completed (read-only check, 17 December 2026); historical note follows (see §H2, Product Owner acceptance) |
| SCH-028 | School Management Committees & Membership Register | C | C | P | Candidate 0030 | None |
| SCH-029 | School Compliance Documents & Renewal Tracking | C | C | P | Candidate 0031; production storage and scanner not selected | None |
| SCH-030 | School Branding & Official Document Identity | C | C | P | Candidate 0031 | None |
| SCH-031 | Configurable Institutional Reference-Number Sequences | C | C | P | Candidate 0031; no production caller of allocation | None |
| SCH-032 | Academic Year Rollover & Configuration Cloning | C | C | P | Candidate 0034 | None |
| SCH-033 | School Setup Readiness & Onboarding Checklist | C | C | P | Derived; no table | None |
| SCH-034 | Bulk Master Data Import & Export | C | C | P | Candidate 0034 | None |
| SCH-035 | Multi-Campus Academic Structure & Facility Associations | C | C | P | Candidate 0033 | None |

## B. Current Implementation Summary
- **Implemented & Verified (`SCHOOL-FOUNDATION-003` + `AUTHORITY-ALIGNMENT-001` + `R1`):** `School` (including nullable `timezone` override inheriting `organization.timezone`), `Campus`, `CampusAdministrator` (resource-specific shared-Campus delegation), `SchoolCampusAssignment`, `Organization.organization_type` (`TRUST` vs. `STANDALONE_SCHOOL`), `onboarding_status` (`0018`, `0019`), `WorkspaceContext` (`0026`, activated, session-bound with `AuthContext.tenant_only` & mixed-authority isolation), School-owned `Role` (`scope_type`/`school_id`), Governing Principal protection (`is_governing_principal`, strictly non-delegable `school_principal.manage`), `campus.manage_shared`, `GET /api/v1/auth/workspaces`, `POST /api/v1/auth/workspaces/select`, `POST /api/v1/organizations/standalone-school`, `GET/POST /api/v1/organizations/{id}/schools`, `GET/PATCH /api/v1/organizations/{id}/schools/{school_id}`, `GET/POST /api/v1/organizations/{id}/schools/{school_id}/campuses`, `.../campuses/{campus_id}`, `GET/POST /api/v1/organizations/{id}/campuses`, `GET/PATCH /api/v1/organizations/{id}/campuses/{campus_id}`, `GET/POST /api/v1/organizations/{id}/campuses/{campus_id}/administrators`, `POST .../administrators/{admin_id}/revoke`, `GET /api/v1/organizations/{id}/campus-assignments[/{assignment_id}]`, `GET/POST /api/v1/organizations/{id}/schools/{school_id}/campus-assignments`, `POST .../end`, `POST .../cancel`, `POST .../schools/{school_id}/members/{membership_id}/remove`, `GET/POST .../schools/{school_id}/governing-principals[/{assignment_id}/revoke]`, school-scoped `Access` filtering, least-privilege `TrustShell` (`DEF-P3-001`), permission-aware School `<Select>` (`OBS-P3-001`), and Next.js `/trusts/onboard-school` + `/trusts/[trustId]/schools` UI.
- **Implemented & Verified (`SCHOOL-FOUNDATION-004`, DB & Backend, `0028`, persistently activated 15 December 2026):** Configurable Academic Foundation (`app/academics/`, `api/academics.py`, `api/academic_schemas.py`): `AcademicBoard`, `AcademicTemplate`, `AcademicTemplateVersion` (`CBSE`, `CISCE`, `GSEB` starter templates), versioned/effective-dated `SchoolAcademicConfig` (with `from-template` cloning, `source_config_id` cloning, `ACTIVATE`/`ARCHIVE`, and `is_locked_for_history` immutability), `AcademicYear` (`DRAFT`/`ACTIVE`/`CLOSED`/`ARCHIVED`, dynamic School timezone inheritance/override), `AcademicTerm`, `AcademicCalendarEntry`, `AcademicDepartment` (School-owned, independent of class hierarchy), `AcademicStream`, `AcademicLevel` (cycle-checked parent hierarchy), `AcademicClass`, and `AcademicSection` (optional stream, capacity), plus `academic.view`, `academic.manage`, and `academic_calendar.manage` permissions.
- **CANDIDATE — implemented and verified as reported by the implementation agent, awaiting Technical Architect acceptance (`SCHOOL-FOUNDATION-005`, DB & Backend; `0029` activated 16 December by exception):** *(The design details below are proposed engineering choices until accepted. Agent-reported evidence: `259/259` unit and structural tests and `686/686` focused disposable MariaDB tests. The runs may overlap and are not a unique-test count.)*
  - `SCH-020` (`app/policies/`): `PolicyDefinition` (6 starter definitions, including `SYSTEM_ONLY` `security.audit_trail_required` and non-mandatory `legal.student_record_retention_years`), `PolicyVersion` (versioned, effective-dated, `scope_key` computed uniqueness, `VERIFIED` guard for mandatory `LEGAL` rules, 6-tier deterministic precedence `SYSTEM_MANDATORY -> MANDATORY_LEGAL -> TRUST_MANDATORY -> SCHOOL_OVERRIDE -> TRUST_DEFAULT -> SYSTEM_DEFAULT`).
  - `SCH-014` (`app/policies/`, `app/approvals/`): typed `SchoolSetting` (effective-dated, Trust inheritance/non-overridable guard) and configurable `ApprovalPolicyRule` (`0` seeded by default, `DRAFT -> ACTIVE -> RETIRED`, integrated into `create_approval_request` with separation-of-duties and workspace isolation).
  - `SCH-013` (`app/academics/`): `AcademicProgressionRule` (`PROMOTE`, `GRADUATE`, `RETAIN`, `ALTERNATIVE_PATHWAY`, contradiction guard on active default `PROMOTE`, cross-config/inactive-target refusal, read-only `resolve_progression_for_user` preview).
  - `SCH-004` & `SCH-015` (`app/organizations/service.py`, `app/authz/workspaces.py`, `app/academics/service.py`): explicit `transition_school_lifecycle` (`POST /schools/{school_id}/lifecycle` with `reason`, `expected_row_version`, `school.deactivated`/`school.reactivated` audit events), `INACTIVE` School workspace permission stripping to `.view` only (`select_workspace_context`), and active-School guards on School operational mutations while preserving historical `.view` reads.
  - Candidate migration `0029_school_foundation_completion.py` (`5` new tables, `4` new permissions `academic_progression.manage`, `policy.view`, `policy.manage`, `approval_policy.manage` granted only to `TENANT_SUPER_ADMIN`, downgrade refusal on customer data/custom grants; `65` total tables, `29` permissions).
- **Persistent Migrations (`0026`, `0027`, `0028`):** `0026`, `0027`, and `0028` (`0028_academic_foundation.py`, activated 15 December 2026 under `SCHOOL-FOUNDATION-004-R2`) are activated on `school_erp_dev` (`60` tables, `25` permissions, `56` `school_erp_dev` grants, `3` starter boards/templates/versions, `alembic check` clean, pre/post backups & disposable restores verified; legacy `school_erp_test` untouched at `0019`). Candidate migration `0029` awaits Product Owner activation. Note: existing ordinary QA School Administrators require explicit permission grants when ready; School-owned role assignment scope is enforced at the application layer (`authz/service.py`, `members.py`); Governing Principal cardinality remains a pending Product Owner decision.
- **Remaining Development** (position of 16 December 2026): milestone acceptance; consolidated Frontend integration and `web/tests/contract/openapi.json` synchronization; deferred School-level privacy-request ownership and permanent School closure; School context in the application bar for Schools inside a Trust. See §A1, §I and §J.

### 16 December 2026 — work since the last documentation checkpoint

*Implemented by Claude Code under explicit Product Owner assignments for Backend and Database work (the default assignment in `AGENTS.md` is Antigravity). Self-verified; not independently accepted unless stated.*

**Expanded activities `SCH-021`–`SCH-035` (candidate `0030`–`0034`).** Regulatory profile, affiliations and committees (`0030`); private documents, branding and numbering (`0031`); mediums, subjects, curriculum, working patterns and shifts (`0032`); Campus facilities, academic associations and capacity plans (`0033`); rollover and bulk import history (`0034`); setup readiness is derived. API inventory: [FOUNDATION-API-REFERENCE.md](../FOUNDATION-API-REFERENCE.md) Part VII.

**Residual remediation (`SCHOOL-FOUNDATION-FINAL-RESIDUAL-REMEDIATION-003`).** 50 findings plus `NR-01`–`NR-12` and `D-01`–`D-07` addressed; full Backend suite `2,041`/`2,041` with a clean `alembic check` on the source at that time. Left open then: `F-31` and `F-33` (coverage, addressed below), `F-34` (documentation, addressed by this pass and awaiting review), `F-46` (Product Owner).

| Defect | Correction |
|---|---|
| `D-01` | New settings, policy activations, working patterns and shifts cannot start before today (School and Trust scope) |
| `D-02` | Past working-day resolution includes activated archived years |
| `D-03` | A predecessor reads as renewed only once its successor starts |
| `D-04` | Numbering schemes can be retired; issued numbers are kept |
| `D-05` | Cancelling a future replacement restores the predecessor (branding, settings) |
| `D-06` | Only associations still applicable today block facility retirement |
| `D-07` | `display_order` `0` is preserved |

**Authorization timing defects.** `AUTHORIZATION-INTERMITTENT-DEFECT-001` (new grants refused after a backward clock step) and the role-assignment expiry defect (ended grants revived by one) led to the authorization clock (`0035`), see [APPLICATION-SECURITY.md](../APPLICATION-SECURITY.md) §15.

**`SCH-015` / `F-33` (verified, PASS).** Bulk catalogue and template routes require School read access; document-link lists return `404` for a parent outside the School; a support context refuses School scoping. 7 new boundary tests.

**`SCH-024` / `F-31` (verified, PASS).** One curriculum consistency rule (`academics/curriculum_lineage.py`) applied to offerings, groups, group items, mediums, unit updates and configuration activation. 17 new tests. Existing contradictory records are not rewritten; already-active configurations are not rechecked; retiring a subject does not change its offerings.

**`SCH-027` (verified, PASS).** Calendar entries of a year archived straight from draft no longer affect day resolution; overlapping shift revisions are refused; same-day retirement honours a later end date; year dates cannot strand year-specific patterns. 9 new tests.

**Independent assessment (`INDEPENDENT-SF-MILESTONE-0035`, read-only, by a separate Claude Code session).** Verdict **BLOCKED — CORRECTION REQUIRED**. Its report exists only in that session's transcript.

| Finding | Severity | Disposition |
|---|---|---|
| F1 Clock witness file written without synchronisation; administrator guard could fail open | High | Corrected (below); **independent re-check outstanding** |
| F2 The `1,219` final run is a 28-file selection, not a full suite | Low | Recorded here; no full run on the final source |
| F3 Fresh-install schema comparison not saved | Low | Saved in the correction rehearsal |
| F4 `0029` seeds from `app.policies.definitions` | Low | Backlog; treat starter definitions as frozen after activation |

The assessor found no other material defect in what it reviewed, and states its limits: it shares a model with the implementer, verified nothing dynamically and did not audit unchanged modules.

**Corrections (`WITNESS-DOWNGRADE-CORRECTION-0035`).** (1) Witness writes are locked across threads and processes; a failed write suspends time-limited assignments; the last-administrator guard refuses when it cannot judge. (2) `0035` refuses to downgrade once the clock holds history.

**Activation update (16 December 2026, later the same day):** candidate labels in the dated entries above and below describe the position before `MIG-EXCEPTION-0035`. Activation does not make any of this accepted.

## C. Capability-Level Status Matrix

| Capability | Database | Backend | Frontend | Unit Tests | Integration Tests | Browser Acceptance | Runtime Readiness | Owner Acceptance | Overall Status |
|---|---|---|---|---|---|---|---|---|---|
| Standalone-School Onboarding | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`) | VERIFIED (disposable) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Trust-Linked Schools & Campuses (Read) | IMPLEMENTED | IMPLEMENTED (schools CRUD + campuses `GET`) | IMPLEMENTED (schools + authorized selector; campuses read-only) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED (`QA-P3-001` Alpha/Beta Campus isolation) | VERIFIED (disposable) | Accepted for implemented read/school scope (`FOUNDATION-REGRESSION-REMEDIATION-001`) | **IMPLEMENTED (Read / School)** |
| Campus Records (`SCH-007`: Principal & Trust CRUD + Shared-Campus Authority) | IMPLEMENTED (`0026`, activated) | IMPLEMENTED (Principal exclusive & `campus.manage_shared` + Trust CRUD) | IMPLEMENTED (`SCH-FE-007`: Trust register, create, amend, activate/deactivate; School view and permitted amendment; read-only associations; verified, PO acceptance pending) | VERIFIED FOR TESTED SCOPE | VERIFIED (`test_org_campus.py`, `test_org_campus_api.py`, `test_authority_alignment_001.py`) | N/A (new APIs) | VERIFIED (disposable) | Pending milestone acceptance (`0026` activated) | **IMPLEMENTED (DB & Backend)** |
| School–Campus Assignments & Historical Lifecycle (`SCH-008`, `SCH-009`, `SCH-016`) | IMPLEMENTED | IMPLEMENTED (Principal & Trust `assign`, `end`, `cancel`, per-School `timeframe`/`as_of`) | NOT STARTED (consolidated Frontend pass) | VERIFIED FOR TESTED SCOPE | VERIFIED (`test_org_assignments.py`, `test_org_campus_api.py`, `test_authority_alignment_001.py`) | N/A (new APIs) | VERIFIED (disposable) | Pending milestone acceptance | **IMPLEMENTED (DB & Backend)** |
| School Timezone & Local Calendar (`SCH-019`) | IMPLEMENTED (`0026`, activated: nullable `school.timezone`) | IMPLEMENTED (dynamic inheritance, set/clear override, per-School `local_date_for_timezone`) | NOT STARTED | VERIFIED (`test_school_foundation_003_unit.py`) | VERIFIED (`test_authority_alignment_001.py`) | N/A | VERIFIED (disposable `0026`) | Pending milestone acceptance (`0026` activated) | **IMPLEMENTED (DB & Backend)** |
| School-Scoped Permissions & Least-Privilege Shell | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED (`DEF-P3-001` `TrustShell` + `OBS-P3-001` selector) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED (`phase3-regression`, `phase4-security`, `closure-verification`) | VERIFIED (disposable) | Accepted for dev (`FOUNDATION-REGRESSION-REMEDIATION-001`) | **IMPLEMENTED** |
| Academic Structure, Board Templates, Years/Terms/Calendars, Departments/Streams, Configuration History (`SCH-010`, `SCH-011`, `SCH-012`, `SCH-017`, `SCH-018`) | IMPLEMENTED (`0028`, activated) | IMPLEMENTED | NOT STARTED (Stage 9) | VERIFIED FOR TESTED SCOPE | VERIFIED (`SCHOOL-FOUNDATION-004` `R1` `646/646` disposable) | N/A | VERIFIED (persistent `0028` activation) | Pending milestone acceptance | **IMPLEMENTED (DB & Backend)** |
| School Lifecycle (`SCH-004`), Progression (`SCH-013`), Settings & Approval Rules (`SCH-014`), Policies & Precedence (`SCH-020`) | CANDIDATE (`0029`; activated 16 December by exception) | CANDIDATE | NOT STARTED | Reported `259/259` | Reported `686/686` | N/A | Rehearsal reported PASS | **Pending** (capacity and calendar ownership checks) | **CANDIDATE** |
| School Data Access & Administrative Workflows (`SCH-015`) | IMPLEMENTED (candidate `0029`) | IMPLEMENTED (`R1` inactive-School context correction) | NOT STARTED | Reported | `R1` `4/4` (`school-erp-verify-68c65d3d`) | N/A | Not activated (`MIG-02`) | **Technical closure ACCEPTED** (Technical Architect, `R1`) | **IMPLEMENTED (DB & Backend, approved administrative scope)**. School-level privacy-request ownership and permanent School closure are separately deferred |
| Expanded scope `SCH-021`–`SCH-035` | CANDIDATE (`0030`–`0034`) | IMPLEMENTED (tracker: `SCH-024`, `SCH-027` Pending) | NOT STARTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (disposable; §H) | N/A | Not activated (`MIG-02`) | **Pending** | **CANDIDATE** |

## D. Database Implementation
- **Tables:** `school` (composite UK `(organization_id, id)`, `school_code`, `status`), `campus` (`campus_code`, `address_json`), `school_campus_assignment` (dated assignment; overlapping periods prevented by `service.assign_campus`), `organization` (`organization_type`, `onboarding_status`, `onboarding_key`, single-school enforcement for `STANDALONE_SCHOOL` in migration `0019`).
- **Privileges:** `school_erp_app` holds `INSERT` and column-scoped `UPDATE` on `school`, `campus`, `school_campus_assignment`.

## E. Backend Implementation
- **API (`backend/app/api/organizations.py`):** `POST /organizations/standalone-school`, `GET/POST /organizations/{id}/schools`, `GET/PATCH /organizations/{id}/schools/{school_id}`, `GET /organizations/{id}/schools/{school_id}/campuses`, `GET /organizations/{id}/schools/{school_id}/campuses/{campus_id}`, `GET/POST /organizations/{id}/campuses`, `GET/PATCH /organizations/{id}/campuses/{campus_id}`, `GET /organizations/{id}/campus-assignments`, `GET /organizations/{id}/campus-assignments/{assignment_id}`, `GET/POST /organizations/{id}/schools/{school_id}/campus-assignments`, `POST /organizations/{id}/schools/{school_id}/campus-assignments/{assignment_id}/end`, `POST /organizations/{id}/schools/{school_id}/campus-assignments/{assignment_id}/cancel`.
- **Services (`backend/app/organizations/`):** `onboarding.py` (`onboard_standalone_school`), `schools.py`, `campuses.py` (HTTP-facing Campus & Assignment operations with `timeframe`/`as_of` effective-date queries), `timezones.py` (`validate_iana_timezone`, `local_date_for_timezone`), `service.py` (`create_campus`, `update_campus`, `assign_campus`, `end_assignment`, `cancel_assignment` with `expected_row_version`), `repository.py` (`_schools`, `_campuses` using `access.school_filter()`).

## F. Frontend Implementation
- **Routes:** `web/src/app/trusts/onboard-school/page.tsx` (`OnboardSchool`), `web/src/app/trusts/[trustId]/schools/page.tsx`.
- **Navigation (`web/src/components/app-shell.tsx`):** `MainNav` displays `"My school"` instead of `"Organizations"` when a user's memberships are exclusively `STANDALONE_SCHOOL`.
- **Brand context (`BRAND-001`):** the application bar shows the authorized organization name under VEENAKSHARA. A standalone school shows its own name; a school inside a Trust shows the Trust's name until authorized school selection exists.

## G. Security and Authorization
- School-scoped permissions (`school.view`, `school.manage`, `campus.view`, `role.assign`, `audit.view`, etc. in `CATALOGUE`) are checked per `school_id` via `Access.allows(permission, school_id)`.
- Standalone-school onboarding enforces `PlatformContext` + `require_platform_owner` and idempotency via `onboarding_key`.

## H. Verification Evidence
- Backend disposable suites (`test_foundation_fix_001.py`, `test_org_school.py`, `test_org_campus.py`, `test_org_assignments.py`, `test_school_permissions.py`) included in `DB-MIGRATION-001` disposable `1,204`-pass run.
- **`BRAND-001` (2026-12-10, Claude, run `b580895d`):** standalone-school onboarding and school-scope specs re-ran on the rebranded UI (`18/18`); the standalone school's name appears in the application bar for its administrator.
- **`FOUNDATION-CLOSURE-002` (2026-12-10, Claude, run `d3ae30e9`):** in the browser the activated owner onboarded a standalone school; a Super Administrator added two schools to a Trust; a staff member with a school-scoped role saw only the assigned school (API-layer: the other school is refused with `404`, not disclosed). Campus screens were not part of this run.

- **`AUTHORITY-ALIGNMENT-001` (2026-12-15, Antigravity, disposable MariaDB `0026`):**
  - Disposable MariaDB `0026` rehearsal (`infrastructure/verify-environment.ps1 -Port 3320`, `school-erp-verify-26be94ad`, `0026 (head)`, `alembic check` clean, `47` tables, `92` table grants, backup/restore/restart/damaged-backup drills verified, disposable container removed): **`423/423` passed** (`116.22s`) across `test_authority_alignment_001.py`, `test_org_campus_api.py`, `test_org_campus.py`, `test_org_assignments.py`, `test_org_school.py`, `test_org_schema.py`, `test_org_isolation.py`, `test_access_roles.py`, `test_access_escalation.py`, `test_org_boundaries.py`, `test_route_security_structural.py`, `test_foundation_fix_001.py`, `test_school_foundation_003_unit.py`, and `test_school_foundation_002_unit.py`.
  - **Deferred:** Persistent `0026` migration activation (`school_erp_dev` remains at `0025`) and Frontend/OpenAPI synchronization (`web/` untouched).

### Verification since 15 December 2026 (disposable MariaDB only)

Evidence root: `D:\School-ERP-Verification-Evidence\`. Counts overlap and must not be added.

| Run | Result | Scope |
|---|---|---|
| Residual remediation `full-03` | `2,041` passed, `0` failed | **Full Backend suite**, source at that time |
| Intermittent authorization defect | `1,131` distinct tests passing | Selection |
| Assignment-expiry correction | `1,137` passed | Selection |
| Authorization clock implementation | `2,051` run: `2,048` passed, `3` failed; then `863` passed | 85 of 88 test files |
| `SCH-015`/`024`/`027` final verification | `1,219` passed, `0` failed | 28-file selection |
| `0035` corrections | `870` run: `867` passed, `3` test-side failures; `11` rerun passed | 6 files |

| `SCH-014`/`SCH-027` precedence and historical records (candidate `0036`) | Run 4 (broad, 20 min): `1,198` passed, `2` test-side failures (route inventory; a test relying on draft-year entries), both corrected. Final run `school-erp-verify-f4132614` (port 3333, `0036 (head)`): **`1,136` passed, `0` failed** (400 s), 12 files, followed by backup/restore, restart and damaged-backup drills (verified) and removal of the environment | Selection |

### H2. `SCH-014` / `SCH-027` correction (candidate `0036`, not activated)
- **`SCH-014`:** `approval_policy_rule.is_mandatory` (Trust scope only; check constraint). Resolution is deterministic: mandatory Trust > School > Trust, ties by later `effective_from`, then higher id. A School rule overlapping an active mandatory rule is refused at creation and activation; a later mandatory rule displaces School rules without rewriting them (audited). `approval_request.policy_rule_id` records the governing rule; earlier requests stay `NULL` and are never reinterpreted. `GET /approval-policy-rules/resolve` previews. Rule dates use the School-local date. Activation is serialized per scope (organization exclusive for Trust, School row for School). `F-01`, `F-03`, `F-15`, `F-16` re-verified passing.
- **`SCH-027`:** `is_historical`/`historical_reason` on patterns and shifts. They need `school.administer`, a reason, an end date not later than School-local today or the earliest operational record, and are stored RETIRED. Correction is `void-historical` (audited). Draft-year calendar entries no longer affect resolution unless the year is named in a preview. Scheduled retirements can be brought forward; draft end date, Campus and year can be cleared. `calendar_settings_json` rejects reserved keys at any depth (`RISK-SF-002`: no competing source). `F-12`, `F-13`, `F-30` confirmed.
- Downgrade of `0036` refuses while mandatory rules, linked requests or historical records exist. Web `openapi.json` synchronization is outstanding for the Frontend pass.

### H3. Milestone closure and `0036` activation (17 December 2026)
- **Product Owner decisions recorded:** acceptance of `SCH-014` and `SCH-027` (Backend); closure of the School Foundation Database and Backend milestone; controlled activation of `0036` on `school_erp_dev`.
- **Residual backend regression (disposable, port 3334):** `899` tests in `67` files not covered by the two runs above: `898` passed, `1` failed (`test_platform_audit_remediation_001.py::test_a02_11_restore_and_replace_recovery_execution`, "Recovery is only for a suspended only administrator"). The file alone (`10`) and with the authorization-clock, delegation and suspension files before it (`107`) passed. Not reproduced; cause not established; no source involved was changed. Recorded as an intermittent Platform recovery test under `RISK-002` for investigation during Platform Administration development (not reopened now). Of `2,144` collected tests, `1,245` (`26` files) were excluded as covered on the current source and `899` run; no single full-suite run exists.
- **Activation:** `0036` applied to `school_erp_dev` with restore-verified pre and post backups; schema, data, privileges and `alembic check` verified (record in [INFRASTRUCTURE-AND-DATABASE.md](INFRASTRUCTURE-AND-DATABASE.md)). Application sign-in on `0036` has not been run.
- **Retained, not resolved by closure:** `RISK-002` (including `RISK-002-B` and the new intermittent test), `RISK-SF-001`, `RISK-SF-002` (reconciliation accepted with `SCH-027`; keep monitoring), decision L-6 and the earlier open decisions, independent re-check of the two `0035` corrections, a single full-suite run on the final source, production time-source qualification, Frontend and browser acceptance.

**No full-suite run exists on the final source.** No Frontend or browser verification of these capabilities exists.

## I. Outstanding Gaps and Limitations

**Deferred by `MIG-EXCEPTION-0035` to milestone acceptance** (activation already performed, 16 December 2026)
- Independent re-check of the two `0035` corrections; acceptance of the other 16 December passes.
- Assessment finding F4 and the known limitations below.
- `RISK-SF-001` and `RISK-SF-002` remain open.
- Application sign-in and permission checks on `0035` were not run at the time. The three QA accounts were later verified on `0041` in a disposable restore (`SIGNIN-VERIFY-0041`, `15/15`), a separate runtime exercise; it does not resolve the outstanding targeted independent re-check of the two `0035` corrections.

**Product Owner decisions open** (none approved)

| Ref | Question |
|---|---|
| L-1 (`F-46`) | Default Principal permissions |
| L-2 | A person with only an ended School appointment is still assigned to that School by the `0031` backfill (no effect on current dev data) |
| L-3 | **Closed by `004-D-04` (candidate `0036`)**: a mandatory Trust rule wins; Schools override only non-mandatory Trust rules |
| L-4 | **Closed (candidate `0036`)**: historical onboarding records are explicit, administrator-authorised, audited and cannot reach operational dates |
| L-5 | Accept the `0026` downgrade limitation (restore from backup) |
| — | Draft-year calendar entries: **closed** — they never affect real dates unless that year is named in a preview |
| L-6 | Should an open-ended Campus working pattern apply again when the same Campus is reassigned? **Decided no (`DEC-SCH-027`, 20 December 2026); corrected in `SCH-FE-027-R1`** |
| — | Should retiring a subject affect its offerings? |

Earlier open decisions stand: `G-2`–`G-7`, Governing Principal cardinality, School-level privacy ownership, permanent School closure, board-template validation, mandatory regulatory documents.

**Known functional limitations (backlog)**
- Existing contradictory curriculum records are not repaired.
- Numbering allocation has no production caller; a future caller must own retry.
- Platform support grants still compare against the database clock.

**Production qualification (not done)**
- Time: `chrony` with at least three authenticated (NTS) sources, never tested against a running `chrony`; witness path on durable, writable storage outside the database and its backups; `clock_admin recover` after every restore or failover; monitoring of the `degraded` health state; trigger creation with binary logging untested.
- Documents: production storage, malware scanner, retention.
- Full regression of the final source, hosted CI, scale and performance, Frontend, browser and accessibility acceptance.

## J. Dependencies and Next Work
1. Independent re-check of the two `0035` corrections.
2. Product Owner decisions above, at least those that could change the schema (L-3).
3. ~~Acceptance of the School Foundation Database and Backend milestone (Stage 6)~~ — recorded closed by the Product Owner on 17 December 2026 (§H3); `0029`–`0036` are activated.
4. ~~Expanded Trust Foundation (`TRUST-015`–`019`, Stages 7–8)~~ — Database and Backend complete and activated on 17 December 2026 ([TRUST-FOUNDATION.md](TRUST-FOUNDATION.md)); remaining: the consolidated Foundation Frontend (Stage 9, starting with `web/tests/contract/openapi.json` synchronization), browser acceptance, production qualification and final acceptance (Stage 10).
- **Cross-module dependencies:** `OPS-003` durable jobs are not implemented. Admissions, Student Management and Fees are not started.

## K. Relevant Milestone History
See [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) (`FOUNDATION-FIX-001`, `DB-MIGRATION-001`, `FOUNDATION-REGRESSION-REMEDIATION-001`).

## L. Maintenance Metadata
- **Last Updated:** 2026-12-17 | **Last Activity:** `SCH-014`/`SCH-027` acceptance, `0036` activation and milestone closure recorded; `0037`–`0041` activated; independent School and Trust Foundation assessment (`35` School activities within `54`; `0` confirmed defects; PASS recommendations at workstream level) and `SIGNIN-VERIFY-0041` recorded as separate exercises, neither resolving the retained risks or the `0035` re-check | **Baseline:** `397de05` + uncommitted | **Workstream:** School Foundation

### SCH-FE-007 — Campus records Frontend (18 December 2026, Claude Code)

**Status:** Implemented and focused-verified; Product Owner acceptance, commit and tracker update pending. Baseline `c0c2e2c`.

- **Trust workspace:** new `Campuses` section (side navigation and Trust tab, shown with `campus.view`) at `/trusts/{id}/campuses`: register with status filter and pagination, create, detail, amend, activate and deactivate (with confirmation). Management controls appear only with the Trust-wide `campus.manage`.
- **School workspace:** the existing `/schools/{id}/campuses` list now offers amendment of the Campus where the role holds `campus.manage` for that School, and read-only otherwise. **Activation and deactivation are offered only to the Trust-wide `campus.manage`.** The server remains the authority: a Campus shared with another School still needs `campus.manage_shared` or a Campus-administrator delegation, and the refusal is shown.
- **Associations:** each Campus detail lists its School associations read-only (`GET campus-assignments?campus_id=`); the caller sees only Schools they may view. No assignment is created, changed or ended by Campus edits (verified in the browser).
- **Lifecycle:** the backend supports only `ACTIVE` and `INACTIVE`; there is no retirement and no deletion. The backend does not refuse deactivating a Campus that has assignments (history is kept), so the confirmation says so. Refusal paths exercised: duplicate code (`409`), stale `expected_row_version`, permission (`403`).
- **Address:** the API stores a free-form object. The form edits `line1`, `line2`, `city`, `state`, `postal_code`, `country` and preserves any other keys already present.
- **Reused:** `school-campuses.tsx`, `listSchoolCampuses`/`getSchoolCampus`, `useResource`, `ActionError`, `FormDialog`, `DataTable`, `StatusBadge`. New: `lib/api/campuses.ts`, `campus-common.tsx`, `trust-campuses.tsx`.
- **API operations integrated (5):** `GET/POST /campuses`, `GET/PATCH /campuses/{id}`, `GET /campus-assignments`. Coverage baseline `189 → 184`.
- **Deferred:** `GET /campus-assignments/{id}` and school assignment list/create/end/cancel (`SCH-008`, `SCH-009`, `SCH-016`); `POST /schools/{id}/campuses` (creates a Campus and an assignment together; `SCH-008`); campus administrators, buildings, floors and facilities (`SCH-025`); academic campus associations (`SCH-035`). `campus.manage_shared` delegation has no screen.
- **Verification:** Vitest `344/344` across 9 files (contract and design-system guards, new `campuses.test.tsx` `8/8`, school, dashboard and workspace suites); `tsc` 0; ESLint (`src`, `tests`, `e2e`) 0; browser `6/6` (run `716107c2`, disposable stack, `campuses.spec.ts` with `seed-campuses.py`; a first run failed on a spec fault and a second on a sign-out helper after a full page load, neither a product defect). Not run: full Backend, Frontend or browser suites, production build.
- **Documentation note:** `FOUNDATION-API-REFERENCE.md` §5a says `PATCH` needs Trust-wide `campus.manage`; the service also allows `campus.manage` for the single School a Campus is assigned to (verified in the browser). §3 describes this correctly.

### SCH-FE-008-009-016 — School–Campus assignments Frontend (18 December 2026, Claude Code)

**Status:** Implemented and focused-verified; Product Owner acceptance, commit and tracker update pending. Baseline `c0c2e2c` plus the uncommitted `SCH-FE-007` work.

- **One shared component** (`campus-assignments.tsx`) serves three views, so there is one source of assignment data: the Trust **School assignments** tab on `/trusts/{id}/campuses` (filters by School and Campus); the **School assignments** section of each Campus detail; and the **Assignments and history** tab of the School Campuses page. Each shows **Current**, **Scheduled** and **History** (ended and cancelled). The server classifies rows through the `timeframe` filter (`CURRENT`, `FUTURE`, `HISTORICAL`) and `status=CANCELLED`; the Frontend compares no dates.
- **Actions** (shown with `campus_assignment.manage` for the row’s School; the server decides again): assign an existing Campus (School, Campus, start, optional end; a Campus already used by another School is flagged as shared), create a new Campus with its first assignment in one request (`POST /schools/{id}/campuses`, reusing the Campus form), end (current or scheduled; an end date can only be moved earlier) and cancel (scheduled only). Ended and cancelled rows are read-only. No reason field exists in the API, so none is collected.
- **Shared Campus:** marked **Shared** where more than one School has a current or scheduled assignment within the rows loaded. School users see only their own School’s rows, so the mark appears for them only through the assign dialog’s notice.
- **Preservation:** no call changes the Campus record; reassignment adds a new row and leaves earlier ended or cancelled rows untouched; deactivating a Campus does not alter its assignments (all verified in the browser).
- **API operations integrated (5):** `GET /schools/{id}/campus-assignments`, `POST …/campus-assignments`, `POST …/{assignment_id}/end`, `POST …/{assignment_id}/cancel`, `POST /schools/{id}/campuses`. The organization-level `GET /campus-assignments` (already covered by `SCH-FE-007`) now powers the register and Campus detail. Coverage baseline `184 → 179`.
- **Intentionally unused:** `GET /campus-assignments/{assignment_id}`: every row already carries the full record. Still deferred: Campus administrators, buildings, floors and facilities (`SCH-025`) and academic campus associations (`SCH-035`).
- **Limits found:** (1) the backend refuses ending an assignment in the past (unless recorded today) and cancelling one already in effect, so an ended-in-the-past record cannot be produced from the screen; history rows in the browser run were seeded. (2) A School user cannot see Campuses used only by other Schools, so the Principal “take another School’s Campus” refusal is by invisibility, not a visible server error. (3) Ending or cancelling is refused by the server while dependent academic campus associations exist (`SCH-035`); the message is shown.
- **Verification:** Vitest `348/348` across 9 files (contract and design-system guards, new `campus-assignments.test.tsx` `9/9`, `campuses.test.tsx`, school, dashboard and workspace suites); `tsc` 0; ESLint (`src`, `tests`, `e2e`) 0; browser `4/4` (`campus-assignments.spec.ts`, run `aabb30ee`) plus the `SCH-FE-007` spec re-run `6/6` (run `5671f0de`) because its Campus detail changed (first run failed on the renamed table, a spec update, not a defect). Disposable stacks removed. Not run: full suites, production build.

### SCH-FE-002-004-019 — School registration, lifecycle and Indian Standard Time (18 December 2026, Claude Code)

**Status:** Implemented and focused-verified; Product Owner acceptance, commit and tracker update pending. Baseline `c0c2e2c` plus the uncommitted `SCH-FE-007` and `SCH-FE-008-009-016` work.

- **Locked Product Owner decision (Gujarat-first, IST-only MVP).** The initial launch targets Trusts, Schools and students in Gujarat, India. The institutional business time zone is **Indian Standard Time (IST), `Asia/Kolkata`, UTC+05:30**. International markets, multi-time-zone configuration, timezone dropdowns, student-specific zones and routine timezone setup by Trust administrators or Principals are outside the MVP. The decision adds no geographical address restriction, location verification or change to tenant eligibility. The backend and database timezone capability is **kept** for later expansion; no field was removed and no migration made. UTC storage, audit and API timestamps are unchanged.
- **Backend timezone behaviour found (not changed).** `organizations.timezone` is mandatory and validated as an IANA name (`validate_iana_timezone`; a fixed offset is refused). `schools.timezone` is nullable: `NULL` means inherit. `SchoolOut` returns `timezone`, `effective_timezone` (`school.timezone or organization.timezone`) and `timezone_inherited`. `POST /schools` (`SchoolCreateIn`) has **no** timezone field, so a new School always inherits its organization’s zone; `PATCH /schools/{id}` can set one. Registering an organization or standalone School requires a `timezone`. Working-day resolution and effective-dated defaults use `school.timezone or organization.timezone`, falling back to `Asia/Kolkata` only if the organization record is missing.
- **Server enforcement boundary (FR-18).** The backend is **not** IST-only: `POST /organizations`, `POST /organizations/standalone-school`, `PATCH /organizations/{id}` and `PATCH /schools/{id}` accept any valid IANA zone (the disposable seed created a `Europe/London` organization through the service layer). The IST-only behaviour is therefore a **Frontend and onboarding-default** decision, not a server guarantee; a direct API caller can set another zone, and a non-IST School inherits a non-IST Trust. Risk: a product inconsistency for such records only, no data corruption. Minimum proposed correction (not implemented, needs Product Owner approval): reject a `timezone` other than `Asia/Kolkata` on those four operations for new records while leaving stored values and the column untouched. Existing non-IST records are not amended; they are shown exactly as the server reports them.
- **Frontend changes.** One shared note component (`TimezoneNote`) replaces every timezone selector in the Trust register form, the Trust profile edit form, the Platform Trust and standalone-School onboarding wizards and the Trust’s standalone-School form; requests send the constant `Asia/Kolkata` through `INSTITUTION_TIME_ZONE` (`lib/format.ts`). Trust edits send only changed fields, so an existing non-IST Trust zone is left alone. Time zone is shown as read-only “Indian Standard Time (IST)” when the server’s effective zone is `Asia/Kolkata` and as the server’s own identifier otherwise. Registering a School (`Add a school`) needs no zone and ends with an “Open its profile” handoff; readiness (`SCH-033`) is **not** implemented or faked, and `GET /schools/{id}/readiness` stays uncovered.
- **Lifecycle (SCH-004).** The School register has a status badge and per-row Open / Deactivate / Reactivate; the School profile has the same action. Both use `POST /schools/{id}/lifecycle` with a required reason (500 characters) and the record version, behind `school.administer`; the server’s refusals (already in that state, stale version, no permission) are shown in the dialog. No permanent closure or deletion exists. After success the register and profile reload and the workspace is re-resolved (`useWorkspace().retry()`); an inactive School’s workspace becomes view-only, so a Principal who deactivates their own School loses the edit and lifecycle controls and needs a Trust administrator to reactivate. The re-resolution remounts the screen, so the confirmation is handed across the remount (`takeLifecycleNotice`).
- **Local dates (SCH-019).** `todayAtInstitution()` and `formatDate`/`formatDateTime` use `Asia/Kolkata` through `Intl` (no hand-written offset). The School profile has a read-only “Working day” check (`GET /schools/{id}/working-day-resolution`, `academic.view`) showing the server’s answer; it adds no working-pattern, shift or calendar editing (`SCH-027`, `SCH-011`).
- **API operations integrated (2):** `POST /organizations/{id}/schools/{school_id}/lifecycle`, `GET /organizations/{id}/schools/{school_id}/working-day-resolution`. Registration reuses the existing `POST /schools`. Coverage baseline `179 → 177`. No timezone management client was added.
- **Verification:** `tests/components/school-ist-lifecycle.test.tsx` `12/12`; `tests/contract` + `tests/components` `668/668` (37 files, broader than the focused selection: it was run once after the shared-form change); `tsc` 0; ESLint (`src`, `tests`, `e2e`) 0; browser `8/8` (`school-ist.spec.ts`, run `57119936`, after five earlier runs fixed spec and two Frontend defects: the IST label shown for a non-IST School’s working-day section and for a non-IST Trust’s Add dialog, and the lost lifecycle confirmation after workspace re-resolution). Not run: the Platform Trust and standalone-School onboarding wizards in a browser (no Platform Owner seeded; their request body is covered by existing unit tests), full suites, production build.

### SCH-POLICY-001 — IST enforcement and Trust-level School lifecycle (18 December 2026, Claude Code, Product Owner-authorized Backend and Frontend correction)

**Status:** Implemented and focused-verified; Product Owner acceptance, commit and tracker update pending. Supersedes, for `SCH-FE-002-004-019` above, the “Server enforcement boundary” finding and the Principal self-deactivation behaviour. No schema change, migration or persistent data change.

- **DEC-IST-001 (approved).** Backend: `require_institution_timezone` (`app/organizations/timezones.py`) is applied to organization registration, standalone onboarding (and its School step), organization amendment, School amendment (the *resulting* zone, so clearing an override under a non-IST organization is refused) and School creation (409 under a non-IST organization; nothing is altered). Only a newly set value is checked, so older non-IST records keep accepting unrelated amendments and keep their truthful `effective_timezone`.
- **Older non-IST records.** Frontend shows the stored zone as is; the working-day default date uses the zone shown. The Trust profile offers one correction only, a “Change to Indian Standard Time” checkbox, for a non-IST Trust. A non-IST School override has no screen control; it can be corrected through `PATCH …/schools/{id}`. No general migration was done.
- **DEC-SCH-001 (approved).** `transition_school_lifecycle` and the `status` field of `update_school` require organization-wide `school.administer` (`access.require("school.administer")` with no School). The Principal bundle and the School-scoped uses of `school.administer` are unchanged. The Frontend shows Deactivate and Reactivate only for `can("school.administer")` in the active workspace; School users see the status read-only.
- **Existing tests amended:** `test_academic_foundation.py` and `test_authority_alignment_001.py` set a New York override through the API; they now arrange it as an older record (and assert the new 422).
- **Verification:** new `tests/test_sch_policy_001.py` `4/4` (HTTP, disposable MariaDB); affected existing Backend files in three disposable shards, `521` passed and `0` failed (`61` + `385` + `75`); Vitest `402/402` (contract, design-system and affected component files), new School IST tests included; `tsc` 0; ESLint 0; browser `8/8` (`school-ist.spec.ts`, run `972dcf08`), including the Platform Trust and standalone-School onboarding wizards not browser-verified before. Coverage baseline unchanged at `177`. Not run: full Backend or Frontend regression, production build.

### SCH-FE-010-011 — Academic boards, templates, years and calendars (18 December 2026, Claude Code)

**Status:** Frontend implemented and focused-verified on the existing Backend; Product Owner acceptance, commit and tracker update pending. No Backend, schema or persistent data change. Recommendation: `SCH-010` complete; `SCH-011` partial until the overlap question below is decided.

- **Screen:** `/trusts/{trustId}/schools/{schoolId}/academic-setup` (tabs: boards, templates, years, calendars), in the School navigation and linked from the School profile. Trust templates keep their `TRUST-018` screen; it is linked, not duplicated.
- **Boards (`SCH-010`):** a board is selected per School academic configuration (`source_board_id`), so one School may hold configurations for several boards. The screen states that this is not affiliation or recognition (`SCH-022` untouched). Product templates are read-only; using one creates a new configuration and overwrites nothing. Only list, create, copy, from-template and activate are offered; hierarchy editing, rename and archive stay with `SCH-012`/`SCH-018`.
- **Years and calendars (`SCH-011`):** draft → active → closed → archived (draft may also be archived). Closed and archived years are read-only. Terms and entries are added, amended or cancelled, never deleted. A draft year is labelled “Not in effect”, matching the server’s working-day resolution. “Current” is decided on the year’s effective (IST) date.
- **Verification:** Vitest `421/421` (contract, design-system and affected component files, `9` new); `tsc` 0; ESLint 0; browser `6/6` (`academics.spec.ts`, run `60c837ab`, disposable). Coverage baseline `177` → `161`. Not run: full regression, production build, Backend tests (no Backend change).
- **Backend gap (open, Product Owner decision):** nothing refuses academic years whose dates overlap, or more than one `ACTIVE` year in a School (verified over HTTP in the browser run). `FR-12`/`AC-011-03` expect an overlap refusal. The Frontend adds no rule of its own. Where two activated years cover a date, the server’s resolution prefers the active one activated latest.
- **Other limits:** a calendar entry’s term is chosen when it is created (the update API has no term field); the calendar is a table, not a month grid; the configuration and calendar year pickers read the first `100` records.

### SCH-POLICY-002 — Academic year overlap and effective-year integrity (18 December 2026, Claude Code, Product Owner authorised Backend change)

**Status:** implemented and focused-verified; Product Owner acceptance, commit and tracker update pending. Closes the Backend gap recorded under `SCH-FE-010-011`.

Scope is one School. A year archived straight from draft never took effect and is ignored.

- **Effective years:** no two years that are or have been in effect (`ACTIVE`, `CLOSED`, or archived after activation) may share a date in one School, whatever their academic configuration. Working-day resolution has no configuration dimension, so a second one would be ambiguous. Checked at activation and when an active year is amended.
- **Planning years:** two years may share dates only when each names a different academic configuration lineage (`config_code`; all its versions count as one). A year with no configuration cannot share dates with any year. Checked at creation, amendment and rollover.
- **Ranges** are inclusive; adjacent years are allowed; future non-overlapping years may be prepared.
- **Rollover:** the destination may not overlap its source year; preview reports `DESTINATION_YEAR_OVERLAP`.
- **Overlaps already on record** are not repaired. Such a year can still be renamed or moved to reduce the overlap, never to enlarge it.
- **Concurrency:** every write holds the School row lock and checks with a locking read. No schema change.

- **Code:** `app/academics/service.py` (`assert_year_dates_free`), `app/academics/rollover_service.py`, `tests/test_sch_policy_002.py`; screen wording and browser journey.
- **Limit (accepted by the Product Owner, 18 December 2026, for now):** parallel board calendars in effect together are not supported. Persistent data was not inspected; where overlapping effective years already exist, resolution still prefers the active year activated latest.

### SCH-FE-012-017-018 — Academic structure, departments and configuration history (18 December 2026, Claude Code)

**Status:** Frontend implemented and focused-verified on the existing Backend; Product Owner acceptance, commit and tracker update pending. No Backend, schema or persistent data change.

- **Screens:** Academic Setup gains **Configurations** (register; detail with structure overview, levels, classes, sections, streams; details, new version, activate, archive; as-of view) and **Departments**.
- **Model:** departments belong to the School; levels (optional parent), streams (optional department), classes (optional level and department, `allows_streams`) and sections (one class, fixed; optional stream) belong to one configuration. Codes are fixed; units are deactivated, never deleted.
- **History:** a configuration that an academic year has used, or an archived one, has a read-only structure; a change means a new version (same `config_code`). A configuration not yet used is amended in place, so no earlier form of it is kept. History shows the department name recorded on the unit. The as-of date filters levels, classes and sections, not streams.
- **API:** `14` operations newly covered (configuration detail, update, archive; departments list, create, update; create and update of levels, streams, classes, sections); coverage baseline `161` → `147`. The four per-unit list operations stay unused because the detail call returns them.
- **Template independence:** reuses `TRUST-018` evidence (`trust-templates.spec.ts` AC-16), not rerun.
- **Verification:** Vitest `446/446` (15 files, `11` new); `tsc` 0; ESLint 0; browser `academic-structure.spec.ts` `7/7` (run `890a3da2`) and `academics.spec.ts` `6/6` (run `a87ec113`), disposable. Not run: full regression, production build, Backend tests.
- **Backend defect found (corrected by `SCH-FE-018-R1` below):** effective-date changes on levels, classes and sections, and class/section display-order changes, are missing from the audit diff in `app/academics/service.py`; a change of only those fields writes no audit event. Proposed fix: add the fields to the three before/after dictionaries, with a test.
- **For School Foundation milestone acceptance (Product Owner, 18 December 2026):** run a read-only check of `school_erp_dev` for overlapping effective academic years left from before `SCH-POLICY-002`.

### SCH-FE-018-R1 — Academic unit audit integrity (18 December 2026, Claude Code, Product Owner authorised Backend correction)

**Status:** corrected and focused-verified; Product Owner acceptance and commit pending. Resolves `RISK-SF-006`.

- **Cause:** the before/after comparison behind `academic.level|class|section.update` listed only some mutable attributes, and an empty difference writes no event.
- **Corrected:** level `effective_from`/`effective_to`; class and section `display_order`, `effective_from`/`effective_to`. Department, stream and configuration comparisons were already complete. Same event, one per amendment; no schema change. Past amendments made without an event cannot be reconstructed.
- **Streams and as-of:** `academic_stream` has no effective dates, so the as-of view does not filter streams. Existing model boundary, unchanged.
- **Verification:** `tests/test_sch_fe_018_r1.py` (`7` tests) with affected Backend files in disposable MariaDB shards.
- **Found, not changed (outside this assignment):** amending only a calendar entry's `description` or `is_working_day` also writes no audit event (`RISK-SF-007`).

### SCH-FE-011-R1 — Calendar entry audit integrity (18 December 2026, Claude Code, Product Owner authorised Backend correction)

**Status:** corrected and focused-verified; Product Owner acceptance and commit pending. Resolves `RISK-SF-007`.

- **Cause and fix:** the before/after comparison behind `academic.calendar.update` omitted `description` and `is_working_day`; both are now included. Working-day rules, lifecycle and schema unchanged.
- **Reproduction:** `tests/test_sch_fe_011_r1.py` on the uncorrected code, `5` failed and `2` passed; after the correction all `7` pass within a `49`-test disposable shard with the affected calendar and academic files.
- **Limit:** amendments made without an audit event before this correction cannot be automatically reconstructed.

### SCH-FE-011-R1 — Calendar entry audit integrity (18 December 2026, Claude Code, Product Owner authorised Backend correction)

**Status:** corrected and focused-verified; Product Owner acceptance and commit pending. Resolves `RISK-SF-007`.

- **Cause and fix:** the before/after comparison behind `academic.calendar.update` omitted `description` and `is_working_day`; both are now included. Working-day rules, lifecycle and schema unchanged.
- **Reproduction:** `tests/test_sch_fe_011_r1.py` on the uncorrected code, `5` failed and `2` passed; after the correction all `7` pass within a `49`-test disposable shard with the affected calendar and academic files.
- **Limit:** amendments made without an audit event before this correction cannot be automatically reconstructed.

### SCH-FE-013 — Class progression and promotion rules, Frontend (18 December 2026, Claude Code)

**Status:** implemented and focused-verified; Product Owner acceptance and commit pending. No Backend or schema change.

- **Screen:** School Academic Setup, tab *Progression rules*: register per configuration, draft creation, activation, retirement or cancellation, read-only history and the read-only "which rule applies" check.
- **Model:** rules live inside one configuration; outcomes `PROMOTE`, `GRADUATE`, `RETAIN`, `ALTERNATIVE_PATHWAY`; states `DRAFT`, `ACTIVE`, `RETIRED`, `CANCELLED`; `effective_to` is exclusive; rules cannot be edited; no student is moved.
- **Not offered:** `criteria_json` entry (no approved criteria meaning), cross-configuration progression, templating.
- **Verification:** `401` Vitest tests (contract and six component files), TypeScript and ESLint clean, browser `progression` `5/5`, `academics` `6/6`, `academic-structure` `7/7` on disposable infrastructure. Uncovered API operations `147` to `142`.
- **Open:** `RISK-SF-008` (Backend rule-integrity limits).

### SCH-FE-013-R1 — Progression rule integrity (18 December 2026, Claude Code, Product Owner authorised Backend correction)

**Status:** corrected and focused-verified; Product Owner acceptance and commit pending. Resolves `RISK-SF-008`. No schema change.

- **Policy:** see `ARCHITECTURE-DECISIONS.md`, `SCH-013` (the stream question was decided as `DEC-PROG-001`).
- **Frontend:** stream choices are offered only for classes that allow streams.
- **Verification:** `tests/test_sch_fe_013_r1.py` on the uncorrected code `10` failed and `3` passed; after correction all pass. Disposable shards `37` and `293` passed; browser `progression` `7/7`; component and design-system files `21/21`; TypeScript and ESLint clean.
- **Existing data:** persistent records were not inspected or changed. Include a read-only check for conflicting progression rules in the School Foundation milestone acceptance.

### SCH-FE-013-R2 — Stream-aware cycles and class stream dependencies (18 December 2026, Claude Code, Product Owner authorised)

**Status:** implemented and focused-verified; Product Owner acceptance and commit pending. Closes `RISK-SF-008`. No schema or Frontend source change.

- **Decisions:** `DEC-PROG-001` and `DEC-PROG-002` (`ARCHITECTURE-DECISIONS.md`, `SCH-013`).
- **Verification:** `tests/test_sch_fe_013_r2.py` before the correction `10` failed and `5` passed; after it `15/15`. Affected progression, academic structure, audit and academic year tests passed in disposable shards; browser `progression` `7/7` including both new refusals.
- **Superseded test:** the `R1` test asserting that an unspecified destination stream does not reach stream-specific rules was removed.

### SCH-FE-023-024 — Teaching mediums and curriculum, Frontend (18 December 2026, Claude Code)

**Status:** implemented and focused-verified; Product Owner acceptance and commit pending. No Backend or schema change.

- **Screens:** School Academic Setup tabs *Teaching mediums* (register, assignments, medium check), *Subjects* (register with search and filters) and *Curriculum* (offerings and subject groups).
- **SCH-023:** acceptance criteria met. Limit: a medium has no separate language attribute in the Backend.
- **SCH-024:** partial. Group members cannot be listed or removed (`RISK-SF-009`).
- **Verification:** `429` Vitest tests (contract and component files), TypeScript and ESLint clean; browser `curriculum` `8/8`, `academics` `6/6`, `progression` `7/7`, `academic-structure` `7/7` on disposable infrastructure.

### SCH-FE-024-R1 — Subject group members (18 December 2026, Claude Code, Backend and Frontend)

**Status:** implemented and focused-verified; Product Owner acceptance and commit pending. No schema change.

- **Backend:** subject group responses carry ACTIVE members (`RISK-SF-009`).
- **Screen:** Curriculum lists each group's members and removes them after confirmation; read-only users and locked configurations see members without actions.
- **SCH-024:** the group membership gap recorded under `SCH-FE-023-024` is closed.
- **Verification:** new Backend file `5/5` plus the SCH-024 hierarchy file (`22` passed together), and the other group route tests (`school_foundation_008`, `_008_r1`, `sch015` boundaries) `12/12`; Vitest `434/434`; TypeScript and ESLint clean; curriculum browser journeys `8/8`; baseline `122`.

### SCH-FE-021-022-029 — Regulatory profile, affiliations and compliance documents, Frontend (19 December 2026, Claude Code)

**Status:** implemented and focused-verified; Technical Architect review, Product Owner acceptance and commit pending. No Backend, schema, permission or role change.

- **Navigation:** School side navigation section *Compliance*, linked also from the School profile. Stable addresses under `/trusts/{trustId}/schools/{schoolId}/`: `regulatory-profile` (identifiers at `#identifiers`), `affiliations`, `documents`.
- **SCH-021:** view, record, amend and verify the profile; record, verify, retire and filter identifiers.
- **SCH-022:** register of current, draft and historical records; create, activate, renew, verify, retire; attach a chosen document version as evidence and download it.
- **SCH-029:** register with filters and a needs-attention view; upload, new version, verify, retire, download; scan state, verification and validity shown separately.
- **Reuse:** the Trust document version table and download handling are now one shared component used by both.
- **Verification:** `609` focused Vitest tests (component, contract and design-system files), TypeScript and ESLint clean; browser `compliance` `7/7` on disposable infrastructure with bot protection enforced, at `390`, `768` and `1280` px, and the existing Trust document journeys rerun after the shared version table was extracted. Uncovered operation baseline `284` to `262`. No full regression.

**Not supported by the Backend (not substituted in the Frontend):**

| Gap | Activity | State |
|---|---|---|
| Supporting evidence cannot be removed or unlinked | `SCH-022` | No Backend operation. Links are append-only. |
| Document metadata cannot be corrected | `SCH-029` | No Backend operation. A wrong title, date or officer needs a new record. |
| Document requirements cannot be configured | `SCH-029` | No Backend model or operation. |
| Renewal reminders are not delivered | `SCH-029` | Dates and `renewal_state` are stored and shown; nothing sends. |
| Identifier values are not masked | `SCH-021` | Full values are returned to every holder of `school_regulatory.view`. Whether any identifier needs masking is a Product Owner decision. |
| No revision history read | `SCH-021`, `022` | Only the current values and latest verification are returned; earlier values are in the audit record. |

`SCH-029` is **partial** until metadata correction, configurable requirements and reminder delivery are built or explicitly deferred by the Product Owner. `SCH-022` evidence removal is likewise open.

### SCH-FE-021-022-029-R1 — School compliance functional closure (19 December 2026, Claude Code)

**Status:** implemented and focused-verified, uncommitted; Technical Architect review, Product Owner acceptance and activation of candidate `0043` pending. `school_erp_dev` is unchanged at `0042`. Supersedes the gap table above except reminder delivery.

- **Decisions:** `DEC-COMP-001`–`006` ([ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md)).
- **Schema (`0043`, after `0042`):** new `compliance_requirement`; `institutional_document_link` gains `requirement_id`, `removed_at`, `removed_by_user_id`, `removal_reason` and revised checks; permission `document_requirement.manage` for the Trust Super Administrator role. Application grants in `infrastructure/provision-database.ps1`.
- **Screens:** *Correct details* on a document; *Remove* and removed-evidence history on affiliations; *Required documents* per School and *School requirements* for the Trust; masked identifier explanation; officer by name.
- **Not built:** reminder delivery (deferred, `OPS-003`); a revision-history read for profiles and affiliations.
- **Verification:** backend `1,252` tests passed across the authorization-boundary, route-security, migration, privilege and R1 files; document, affiliation, Trust-document and audit files passed in an earlier related run (its `7` failures were fixed and rerun); R1 file `7/7` with backup, restore and restart drills; frontend `605` focused Vitest tests, TypeScript and ESLint clean; browser `compliance` `8/8` and Trust documents `10/10` with bot protection enforced, at `390`, `768` and `1280` px. Published operations `562` to `579`; uncovered baseline stays `262`. No full regression.

### SCH-FE-021-022-029-R2 — Compliance final closure and `0043` readiness (19 December 2026, Claude Code)

**Status:** corrections verified on disposable infrastructure and candidate migration verified; **independent review, activation and Product Owner acceptance outstanding**. Uncommitted. `school_erp_dev` is unchanged at `0042`.

- **Reproduced and fixed:** two identical affiliation evidence attachments, or Trust document links, sent together both succeeded; a Trust renewal recorded without a file kept the earlier verification.
- **Completed:** one verification-reset rule for School and Trust documents; `sensitivity` for generic identifiers, masked unless classified public; evidence history with document titles and remover names; a page per School document and links to it; *School Requirements* in the Trust navigation; classification and reset notices on screen.
- **Verified without change:** eligibility of rejected, unscanned, earlier and verified versions; the India date boundary; the other concurrency cases.
- **Evidence:** backend `1,393` tests passed in the related suites with backup, restore, recovery and restart drills; migration and recovery rehearsal `18` passed; frontend `838` Vitest tests, TypeScript and ESLint clean; browser `compliance` `9/9` and Trust documents `10/10` with bot protection enforced; keyboard checks of the compliance dialogs and fit at `390`, `768` and `1280` px. No full regression.
- **Activation:** [MIGRATION-0043-ACTIVATION-RUNBOOK.md](../MIGRATION-0043-ACTIVATION-RUNBOOK.md) (proposed). Code and schema must change together.
- **Still deferred:** reminder delivery (`OPS-003`).

### SCH-FE-021-022-029-R3 — Final residual corrections (19 December 2026, Claude Code)

**Status:** verified on disposable infrastructure, uncommitted; independent review, activation and acceptance outstanding. `school_erp_dev` unchanged at `0042`; migration `0043` unchanged.

- **Fixed:** committee appointment evidence could be attached twice (existing duplicates are left untouched); requirement evidence linking skipped the scan gate; keyboard focus was lost when a confirmed action removed the button that opened the dialog (shared `Dialog`).
- **Scanning:** enforced in production and staging; no scanner or production storage provider is provisioned.
- **Runbook:** [MIGRATION-0043-ACTIVATION-RUNBOOK.md](../MIGRATION-0043-ACTIVATION-RUNBOOK.md) resequenced and rehearsed; recovery needs its own authorization.
- **Open:** classification of `TAX_80G`, `TAX_12A`, `FCRA_REG_NO`, `CSR1_REG_NO` (Product Owner).
- **Evidence:** committee, scanning, eligibility and committee-service tests `58` passed; committee and boundary tests `265` passed; runbook rehearsal `1` passed; frontend `841` Vitest tests, TypeScript and ESLint clean; browser `compliance` `10/10` and Trust documents `10/10` with bot protection enforced. No full regression.

### MIG-SCH-0043-001 — Migration `0043` activation (19 December 2026, Claude Code)

`school_erp_dev` is at `0043` (`MIG-SCH-0043-001`, 19 December 2026): 139 tables, 4 triggers, 124 permissions, 824 application and 244 authority write grants, no `DELETE`. Activated from commit `e03f6a7`. Technical completion only: Product Owner acceptance and production readiness are not claimed. This supersedes the "not activated" statements in the `R1` to `R3` entries above. Evidence: [runbook §7](../MIGRATION-0043-ACTIVATION-RUNBOOK.md). Outstanding: Product Owner acceptance of `SCH-021`, `SCH-022` and `SCH-029`; reminder delivery (approved deferral); classification of `TAX_80G`, `TAX_12A`, `FCRA_REG_NO`, `CSR1_REG_NO`; production scanner and storage.

### SCH-FE-028-030 — School committees and membership; School branding (20 December 2026, Claude Code)

**Status:** implemented and focused-verified on disposable infrastructure, uncommitted; independent review and Product Owner acceptance outstanding. `school_erp_dev` unchanged at `0043`; no migration, permission, role or Backend change. Baseline: `main` @ `15d16aa`, 579 published operations, 202 uncovered at the start.

- **Screens** (stable addresses, for the readiness checklist of `SCH-033`): `/trusts/{org}/schools/{school}/committees` (`committee.view`) and `/trusts/{org}/schools/{school}/branding` (`branding.view`). Side navigation: *Committees* (Governance) and *School Branding* (School); both also linked from the School profile.
- **`SCH-028`:** committee register and detail; add and amend a committee (name, purpose, status; code and type are fixed once recorded, as in the contract); people on record (external person, or a School staff member by link); appointments with designation, office-bearer flag, tenure and label; end an appointment with a reason; current and history views; supporting documents per appointment (attach, list, download).
- **`SCH-030`:** *Current Branding* (effective values and their source from the server's own answer, legal identity shown unchanged, scheduled and draft notices), *School Logo* (effective logo; logos are School documents of category Brand logo, uploaded with the existing document rules), *Branding History* (every version; view, new version from a version, activate with optional replacement, retire).
- **Reused:** `useSchoolCompliance`, `EvidencePicker` (now takes roles and an introduction), `DocumentName`, `documentHref`, `fileProblem`, the Trust branding `SchoolResultView`, `StateBadge`, `Swatch`, `LogoPreview` and `versionState` (types widened, behaviour unchanged), `PanelTabs`, `DataTable`, `FormDialog`, `ResourceView`, `useResource`, `useAction`, IST helpers. No second people, document or appointment model.
- **Contract facts the screens follow:** an appointment can only be created and ended (no edit, cancel or evidence removal); `supporting_doc_ref` is refused, so documents are the only evidence; a School branding profile is create, activate and retire only (a change is a new version); contact details and notes of people are returned only to `committee.manage` holders; `INSTITUTIONAL_MEMBER` needs a staff membership with a role in the School; an invalid logo is refused with `422`, another School's document with `404`; an open-ended current version needs *replace* to be succeeded.
- **Authority:** no screen creates an account, membership, role or permission; the statement is on every screen that records a person or an office.
- **API baseline:** uncovered operations `202` to `188` (the `262` recorded before the Student merge is superseded). Removed: the 14 committee and branding-profile operations. Entries added: none.
- **Evidence:** `16` new Vitest tests; `574` passed in the affected set (new file, School compliance, Trust branding, governance register, workspaces, contract and design-system guards); TypeScript and ESLint clean. Browser `committees-branding` `10/10` against the real Backend on disposable infrastructure (positive and negative authorization, lifecycle and history, duplicate and cross-School and cross-Trust refusals, no new membership, workspace switching, keyboard dialogs, 390/768/1280 px with no overflow). Existing journeys re-run because shared components changed: Trust branding `9/9`, School compliance `10/10`. Not run: full Vitest or Playwright suites, bot-check enforcement (no change to it).
- **Open:** a signatory could reference an active committee appointment (`signatories_json.appointment_id`); the screen keeps signatories as recorded and does not edit them. There is no committee-people edit or deactivate operation, and no appointment-document removal operation; the Frontend offers no substitute.
- **RBAC findings (deferred to the dedicated initiative):** see `RISK-SF-011` in [FOUNDATION-RISKS-AND-INCIDENTS.md](../FOUNDATION-RISKS-AND-INCIDENTS.md).


**Closure addendum (20 December 2026).** Branding signatories: the existing contract already supports a picker. `signatories_json` is validated server-side, and an `appointment_id` must be an ACTIVE appointment of a committee of the same School (another School, another Trust, ended or unknown appointments answer 422). The branding form now offers the School's ACTIVE, in-tenure appointments (read from the committee register, needs `committee.view`) and typed name/designation entries; the version records the chosen name and designation as a snapshot, so a later appointment end or an older version is never rewritten. Committee gaps: the tracker text for SCH-028 does not require person amendment/deactivation, appointment amendment/cancellation or evidence removal, so they are supported lifecycle boundaries (appointments are ended, not edited), not mandatory outstanding work. Verified: 19 component tests; 11/11 real-backend journeys with Turnstile enforcement (published test keys).

### SCH-FE-025-035-026 — Campus facilities; academic Campus and facility associations; capacity plans (20 December 2026, Claude Code)

**Scope.** Frontend only, against the existing Backend (no Backend, schema, migration or permission change; `school_erp_dev` unchanged at `0043`). Implemented in dependency order.

- **SCH-025.** The existing Campus detail (shared by the Trust and School Campus screens) gained *Buildings, floors and facilities*: facilities (code, name, type, building and floor, physical seats, status), buildings, floors, create and amend, inactive and retired records on request, retired records read-only as history. The code, building and floor are fixed once recorded; no deletion exists. Changes follow the server's Campus rule, including shared Campuses. Component: `web/src/components/trusts/campus-facilities.tsx`; client `web/src/lib/api/campus-facilities.ts`.
- **SCH-035.** A *Campus and facilities* tab in Academic setup: effective-dated Campus and facility associations of a configuration with its class, level, stream and section; create, amend, end, retire; Current, Scheduled, Ended and Retired are derived from the server's dates; a configuration locked as history is read-only. Optional by design. Component `web/src/components/academics/location-associations.tsx`; client `web/src/lib/api/academic-planning.ts`.
- **SCH-026.** A *Capacity planning* tab: plans by academic year with scope, Campus, planned and approved seats, period, revision and status; create and edit drafts, revise an approved plan as a new draft, retire, history, and the effective capacity exactly as `GET capacity-resolution` returns it. No enrolment, roster or student history is touched. Component `web/src/components/academics/capacity-plans.tsx`.
- **Approval gate (`BG-1`).** Reproduced, then corrected under Product Owner authorization (see the addendum below and `RISK-SF-012`).

**Contract facts.** Facility `facility_type` is a free capital-letter code (2 to 40); a facility or building with active children, or a facility with a current or future association, cannot be made inactive or retired; a retired record cannot be edited or reactivated. Associations: `effective_to` is exclusive; creating or changing one needs `academic.manage` and `campus.view`; a configuration in use by an academic year (`is_locked_for_history`) refuses new structural associations; an overlapping primary association for the same target is `409`; the Campus must be assigned to the School for the whole period. Capacity plans: `effective_to` is inclusive; one draft or pending plan per scope, year and Campus; a plan for a Campus resolves only when that Campus is named; approval is `academic_capacity.approve`; the protected permission is pinned on any `CAPACITY_PLAN` `APPROVE` rule.

**Verification.** `14` new Vitest tests (`school-planning`); contract guard `491` passed; TypeScript and ESLint clean; real-backend browser `planning` `15/15` with Turnstile enforcement on a disposable stack; `BG-1` reproduction spec `planning-bg1` passed. Not run: full suites. Carried qualification: the SCH-029 test *removes affiliation evidence only with a reason* times out intermittently under parallel load and passes alone (`25/25`); its assertions are unchanged.

**Contract coverage.** `188` to `163`: `9` facility, `10` association, `6` capacity operations (list, create, amend, revise, retire, resolution). Capacity submit, approve and reject were held back until the BG-1 correction, then integrated (`163` to `160`).

### SCH-FE-026-BG1 — Capacity approval correction and completion (20 December 2026)

**Backend (authorized, no schema or migration change).** `planning_service.py`: capacity rule choice goes through the shared `resolve_governing_rule` (mandatory Trust, then School, then ordinary Trust; two rules at the strongest tier are refused); submission checks the rule's create permission, records `policy_rule_id`, writes `approval_request.created` in the same transaction and carries an informative payload. `approvals/service.py`: `resolve_governing_rule(rule_code=None)` resolves by workflow; the School-over-mandatory guard also matches the pinned `CAPACITY_PLAN`/`APPROVE` workflow by target and action. Existing self-approval, stale-version and row-lock protections are untouched.

**Frontend.** Approval detail shows a *Capacity plan* summary (School, year, configuration, unit, Campus, proposed and currently approved seats, revision, period). The capacity register offers *Submit for approval* (optional reason), *View request*, *Approve* and *Reject* (optional reason) at the version the person saw; a draft revision never replaces the approved capacity. `CAPACITY_APPROVAL_ACTIONS_ENABLED` is removed. Whole-School plans are named *Whole School*.

**Verification.** Backend, disposable MariaDB: new `test_sch026_capacity_approval_bg1.py` plus the related approval, capacity and authorization suites. Frontend: `school-planning` (`16`), `school-foundation-002` (`9`), contract guard (`494`), TypeScript and ESLint clean; browser `planning` with Turnstile. **Contract:** uncovered baseline `163` to `160` (capacity submit, approve, reject).

### SCH-FE-027 — Working patterns and School shifts (20 December 2026, Claude Code; Technical Architect review outstanding)

**Scope.** Frontend only, against the existing Backend (no Backend, schema, migration, permission or role change; `school_erp_dev` unchanged at `0043`). Two tabs in Academic setup, *Working patterns* and *Shifts*; no new route or navigation entry. Component `web/src/components/academics/working-time.tsx`; client `web/src/lib/api/working-patterns.ts`.

- **Patterns.** Same days every week, two alternating weeks, or chosen weeks of the month; School-wide or one eligible Campus; any year or one academic year.
- **Shifts.** Code, name, IST start and end, School-wide or one Campus.
- **Lifecycle.** Draft create and amend, activate, withdraw, retire (end now or later, or sooner), past records and voiding for School administrators. Status is read from state and dates: Draft, Current, Current ending, Scheduled, Ended, Withdrawn, with a Recorded history mark. `effective_to` is shown as the first day no longer applying.
- **Resolution.** The server's `working-day-resolution` answer for a date and optional Campus: working or not, the deciding source and the hours. The Frontend computes no precedence.
- **Permissions.** Read `academic.view`; patterns `academic_calendar.manage`; shifts `academic.manage`; past records also `school.administer`. The default Principal role cannot record or void past records.

**Server rules as they behave.** Calendar working-day exception, then holiday or vacation, then pattern (Campus and year, Campus, year, School), then the School's default working days. Overlapping active patterns are refused only for the same Campus and year; shifts only between revisions of one code. Open items: `RISK-SF-014`.

**Acceptance criteria.** AC-01 to AC-17 of the assignment are met on the evidence below. AC-02/03: a year-specific pattern is offered and contract-checked but was not exercised in the browser. AC-06: pattern overlap and repeated shift code in the browser, invalid times and dates in component tests.

**Verification.** `12` new Vitest tests (`school-working-time`); affected component, contract and design-system tests passed (`561`, plus `30` other Academic setup tests); TypeScript and ESLint clean. Real-backend browser with Turnstile enforcement on disposable stacks: `working-time` `7/7` (including refusals, past records, viewer, cross-School and cross-Trust, workspace switching, keyboard dialogs, 390/768/1280 px); regressions `academics` `6/6`, `school-ist` `8/8`, `campus-assignments` `4/4`, `campuses` `6/6`. Draft amendment and shift voiding were not exercised in the browser. Not run: full suites, Backend tests (no Backend change).

**Contract coverage.** Uncovered operations `160` to `148` (six working-pattern and six shift operations).

**Execution runner.** The terminated-run status defect is corrected (`RISK-SF-013`).

### SCH-FE-027-R1 — Working pattern applicability following Campus reassignment (20 December 2026, Claude Code; verified, review outstanding)

**Change (authorized; no schema, migration or permission change).** `extended_service.py`: a Campus pattern resolves only inside its own School–Campus assignment (the rule is in `DEC-SCH-027`); activation and re-targeting refuse a draft left from an earlier assignment; the activation overlap check ignores Campus patterns of other assignment periods, so a new period can be configured while the earlier record is kept. `readiness_service.py` no longer counts leftover Campus patterns. `GET working-patterns` returns three derived fields; `openapi.json` regenerated (additions only).

**Frontend.** The Working patterns tab says when a newer Campus assignment has no pattern of its own (action wording only for those who may manage), shows *Assignment ended* or *Not in effect*, ends the period at the assignment's end, and offers only withdrawal for a stale draft. Ended records stay under *Show ended and withdrawn*.

**Verification.** Before the correction 9 of 10 new tests failed as expected. After it: `339` affected Backend tests and `13` readiness-related tests passed on disposable MariaDB; `565` component and contract tests, then `17` `school-working-time` tests after the last screen change; TypeScript and ESLint clean. The existing test that pinned the old behaviour (`test_a_campus_pattern_follows_the_campus_through_reassignment`) now asserts the approved one. Browser with Turnstile (run `20261220-143714-7d050c`, succeeded): `working-time` `8/8`, `campus-assignments` `4/4`; disposable environments removed.

**Residual at R1 close.** Campus shifts still reapplied after reassignment; corrected in `SCH-FE-027-R2` below.

### SCH-FE-027-R2 — Campus shift lifecycle and reassignment integrity (20 December 2026, Claude Code; acceptance criteria verified, one regression confirmation pending)

**Change (authorized; no schema, migration or permission change).** The `SCH-FE-027-R1` assignment rule now covers Campus shifts (resolution, activation, update, revision overlap), readiness (`RDY-08`) and year rollover (preview and execution). `GET shifts` and `GET working-patterns` return `assignment_id` and the assignment state; `openapi.json` regenerated (additions only; `579` operations, `148` uncovered).

**Frontend.** Ending or cancelling an assignment warns how many Campus working patterns and shifts are set up under it, that they are kept as history, and that a new assignment does not inherit them. The Shifts tab shows the same statuses and reassignment guidance as Working patterns.

**Verification.** Before the correction `13` of `14` new Backend tests failed. After it: `600` affected component and contract tests, TypeScript and ESLint passed. Run `20261220-145058-7cb6fa`: Backend `53` of `54` passed; browser with Turnstile `working-time` `8/8` and `campus-assignments` `4/4`, environments removed. The one failure was a test error (it asked for hours on a Sunday, a non-working day by School default); that test and one other date-dependent one were corrected. Targeted rerun `20261220-151529-6cc013` (both new-shift file and the other shift-consuming suites): **pending**. A date audit found that `campus-assignments.spec.ts` used fixed 2027 dates that would expire on 1 January 2027; they are now relative (TypeScript and ESLint passed; journey rerun `20261220-151746-6d5072`: `4/4` passed, environment removed).

**Targeted rerun `20261220-151529-6cc013`: `TIMED_OUT` at its 20-minute deadline, not a pass.** About `308` of `312` tests had passed with no failure; the deadline was set too short. Its disposable container, volume and network were removed by hand.

**India-time fixtures.** The `SCH-027` test helpers now take "today" from `Asia/Kolkata`, not the host clock; `test_sch027_fixture_clock.py` checks the midnight boundary. Final focused run `20261220-154617-4c7134` (host simulating UTC): `58` of `58` passed, environment removed.

**One confirmation outstanding.** Seven older shift-consuming suites last completed successfully before the shift change (in the `339` run). They showed no failure in the timed-out run, which does not count. Run `20261220-155758-8fb37a`: **pending**.

**SCH-FE-027-R2 acceptance**

| AC | Criterion | Result |
|---|---|---|
| 01 | Valid Campus shift returned | Pass |
| 02 | Stops when the assignment ends | Pass |
| 03 | No revival on reassignment | Pass |
| 04 | New shift applies | Pass |
| 05 | Historical result preserved | Pass |
| 06 | No transfer on cancel and recreate | Pass |
| 07 | Warning shown | Pass |
| 08 | Dismissing the warning changes nothing | Pass |
| 09 | School-wide shift unaffected | Pass |
| 10 | Shared Campus independent | Pass |
| 11 | Existing fallback applies | Pass |
| 12 | IST date boundaries | Pass |
| 13 | Unauthorized requests refused | Pass |
| 14 | Concurrent operations safe | Pass |
| 15 | No history deleted or transferred | Pass |
| 16 | Readiness ignores earlier shifts | Pass |
| 17 | R1 behaviour intact | Pass |
| 18 | Desktop and mobile usable | Pass |

## SCH-FE-014-020 — School Settings: Approval Rules & Institutional Policies (20 December 2026)

Implemented by Antigravity on `main` (`15d16aa` + existing working tree; uncommitted). Database unchanged at `0043`; no backend code changed.

- **SCH-027 7-suite transition confirmation:** Earlier run `20261220-155758-8fb37a` ended `UNKNOWN` before pytest started (leftover container `school-erp-verify-217b8267-db` removed). Run `20261220-151529-6cc013` timed out (`TIMED_OUT`, exit `124`). Replacement run (`task-105`, disposable `school-erp-verify-d5e6d23d`, removed) executed all 7 affected suites (`test_org_boundaries.py`, `test_residual_003_remediation.py`, `test_sch015_authorization_boundaries.py`, `test_school_foundation_008.py`, `test_school_foundation_008_r1.py`, `test_school_foundation_008_unit.py`, `test_sch_fe_011_r1.py`): **289 passed / 0 failed / 0 skipped** (`847.01s`, exit `0`).
- **Delivered frontend:**
  - `web/src/lib/api/policies.ts` covering all 16 endpoints (approval policy rules, policy definitions/versions, School settings, and resolution preview APIs).
  - Consolidated route `/trusts/[trustId]/schools/[schoolId]/settings` (`PanelTabs`/`TabPanel` with Approval rules, Institutional policies, and Operational settings tabs), gated by `policy.view` (read) and `approval_policy.manage` / `policy.manage` (write).
  - Replaced `School Settings` planned placeholder in `school-nav.ts`; fixed `isSchools` so Settings does not also highlight School Profile (`AC-S07`).
  - Honest operational enforcement disclosure: Capacity Approval (`CAPACITY_PLAN` / `APPROVE`) is the active operational consumer of approval rules; multi-step approvals (`required_steps > 1`), delegation (`allow_delegation`), and threshold routing (`threshold_json`) are refused by the backend in this release. Policy definitions and School settings have no operational module consumers yet.
  - **Clarification, 22 December 2026** (the bullet above is kept as the 20 December record and no longer describes the backend):
    - *Delegated approval:* migration `0046` and its service changes (commit `6536a76`, 21 December 2026) enabled `allow_delegation=true`. A delegated approval is considered only when the approver lacks the permission independently and the active rule allows delegation; self-approval stays refused.
    - *Threshold routing:* supported separately by `SCH-014-EXT-001` (20 December 2026), not by `0046`, and only in typed form: `CAPACITY_PLAN` / `APPROVE`, metric `planned_capacity`, operators `GT`, `GTE`, `LT`, `LTE`, `BETWEEN`, non-negative integer values. Other targets, metrics, operators, keys or value types are refused.
    - *Still refused:* multi-step approvals (`required_steps > 1`).
    - *Frontend:* the Approval rules screen still creates rules with `allow_delegation: false`.
- **Verification:** `tsc --noEmit` 0 errors; ESLint 0 errors/warnings on changed/new files; Vitest `447/447` (`api-contract.test.ts` `440/440`, `school-settings.test.tsx` `7/7`); `uncovered-operations.json` reduced **`148 → 132`**. Focused backend run (`task-152`, disposable `school-erp-verify-6c5661fe`, removed): `24/25` passed (`test_sch014_approval_precedence`, `test_sch_policy_001`, `test_sch_policy_002` all passed). **Follow-up closure (20 December 2026):**
  - `test_sch026_capacity_approval_bg1.py::test_competing_decisions_on_one_plan_leave_exactly_one_outcome` root cause fixed: after `assert codes == [200, 409]` passed, the query lacked `include_history="true"` so a winning `REJECTED` outcome was filtered out by `list_capacity_plans` (`planning_service.py:1138-1139`). Updated line 217 and re-ran (`task-197`, disposable `school-erp-verify-477d82fe`, removed): **`7/7` passed** (`47.43s`, exit `0`).
  - Browser acceptance (`web/e2e/school-settings.spec.ts` + `web/e2e/seed-school-settings.py`, `task-243`, disposable `school-erp-verify-e2e-04985d45`, removed): **`5/5` passed** (`29.7s`, exit `0`; report `FOUNDATION-CLOSURE-002-04985d45`).
  - `school_erp_dev` `role_permission = 345` attributed read-only: Role 1 (`TENANT_SUPER_ADMIN`, org 1) `124` + Role 2 (`SCHOOL_ADMINISTRATOR`, org 1, `qa.principal` School 1) `97` (`+88` from `FE-ACCESS-001-R1`) + Role 3 (`TENANT_SUPER_ADMIN`, org 2) `124`.
- **Recommended tracker updates (read-only; Product Owner maintains workbook):** `SCH-014` Frontend **Pending → Partial/Completed pending PO review & browser acceptance** (note delegation/thresholds unsupported in backend release); `SCH-020` Frontend **Pending → Completed pending PO review & browser acceptance**.

## SCH-FE-031-034-032 — Numbering Schemes, Bulk Master Data & Academic Rollover (20 December 2026)

Implemented by Antigravity on `main` (`15d16aa` + existing working tree; uncommitted). Database unchanged at `0043`; no backend code changed.

- **Delivered frontend:**
  - **`SCH-031` Reference Numbering Schemes** (`/trusts/[trustId]/schools/[schoolId]/numbering`): reuses `web/src/lib/api/student-registers.ts` (widened non-breakingly for all 6 backend `REFERENCE_TYPES` and optional `academic_year_code`). Supports register, create draft, activate, retire, and non-consuming preview.
  - **`SCH-034` Bulk Master Data Import & Export** (`/trusts/[trustId]/schools/[schoolId]/bulk-data`): new `web/src/lib/api/foundation-ops.ts` covering all 6 endpoints (entity catalogue, template download, dry-run validation with row-level errors/duplicates, confirmed execute, batch lookup by ID, CSV export).
  - **`SCH-032` Academic Year Rollover** (`/trusts/[trustId]/schools/[schoolId]/academic-rollover`): covers all 3 endpoints (preview with eligible counts/conflicts/skipped superseded associations, confirmed execute with idempotency key, run lookup by ID).
  - Permission-aware `school-nav.ts` links for all 3 routes; excluded from `isSchools`.
- **Two UI/contract bugs caught & fixed during real-browser E2E:**
  1. `SCH-031` default format pattern updated from `{PREFIX}-{YEAR}-{SEQ}{SUFFIX}` to `{PREFIX}-{AY}-{SEQ}{SUFFIX}` (`backend/app/numbering/service.py` accepts `{YYYY}` and requires `{AY}` for `ACADEMIC_YEAR` reset).
  2. `SCH-034` catalogue payload omits `export_permission` (only `get_template()` returns it); updated table column and `canExportSelected`.
- **Verification:** `tsc --noEmit` 0 errors; ESLint 0 errors/warnings; Vitest `455/455` (`api-contract.test.ts` `449/449`, `school-operations.test.tsx` `6/6`); `uncovered-operations.json` reduced **`132 → 123`**. Focused backend (`task-318`, disposable `school-erp-verify-17374a50`, removed): **`9/9` passed** (`38.14s`, exit `0`). Playwright E2E (`task-378`, disposable `school-erp-verify-e2e-b9976586`, removed): **`5/5` passed** (`25.0s`, exit `0`; report `FOUNDATION-CLOSURE-002-b9976586`).
- **Known limitations:** Backend exposes lookup-by-ID only (no list-all endpoints) for `academic-rollovers` and `bulk-master-data/imports`. Tracker workbook returned `PermissionError` (locked externally, e.g. open in Excel) during read-only inspection.

## SCH-FE-015-033-034-R1 — School Readiness, Bulk Import Acceptance & SCH-015 Reconciliation (20 December 2026)

Implemented by Antigravity on `main` (`15d16aa` + existing working tree; uncommitted). Database unchanged at `0043`; no backend code changed.

- **`SCH-033` School Setup Readiness & Onboarding Checklist:** Integrated `GET /api/v1/organizations/{organization_id}/schools/{school_id}/readiness` in `web/src/lib/api/foundation-ops.ts`, created `web/src/components/school-operations/school-readiness.tsx` and route `/trusts/[trustId]/schools/[schoolId]/readiness`, added `school.view`-gated `Setup Readiness` link in `school-nav.ts` (excluded from `isSchools`). Displays backend-calculated summary, incomplete-first checklist, category filter, permission-aware remediation links across all 19 rules (`RDY-01`–`RDY-19`), explicit `RESTRICTED` states, refresh button, and honest readiness boundary notice.
- **`SCH-034-R1` real-browser CSV import acceptance:** Verified actual CSV upload (`TEACHING_MEDIUM`) end-to-end in disposable full stack (`task-433`, `school-erp-verify-e2e-d6e2bd59`, removed): invalid dry-run shows row-level errors and hides execute; valid dry-run confirms `0` records persisted in `/teaching-mediums`; confirmed execution persists `GUJ_E2E`; duplicate re-validation (`FAIL_ON_DUPLICATE`) detects duplicate and blocks execute; batch lookup by ID displays exact `#id`.
- **`SCH-015` reconciliation & isolation:** Existing School Profile, Staff, Roles, Assignments, Campuses, Academic Setup, Settings, Numbering, Bulk Data, Rollover, and Readiness screens satisfy School-scoped administration without duplicating UIs; view-only restrictions and cross-School / cross-Trust refusals (`403`/`404`) verified. Uncovered Campus administrator / governing-principal endpoints remain deferred to the comprehensive RBAC initiative.
- **Verification:** `tsc --noEmit` 0 errors; ESLint 0 errors/warnings; Vitest `452/452` (`api-contract.test.ts` `450/450`, `school-readiness.test.tsx` `2/2`); `uncovered-operations.json` reduced **`123 → 122`**. Playwright E2E (`task-433`): **`4/4` passed** (`19.4s`, exit `0`; report `FOUNDATION-CLOSURE-002-d6e2bd59`).
- **Tracker workbook note:** `C:\Users\amitk\OneDrive\VEENAKSHARA_MVP_Activity_Tracker.xlsx` remained externally locked (`PermissionError`) during read-only inspection.

## RBAC-014-R2-S1 — Teaching assignment foundation (23 December 2026, candidate)

- Code: `backend/app/teaching/`, `backend/app/api/teaching_assignments.py`, migration `0048`, grants `infrastructure/grants/teaching.ps1`, tests `backend/tests/test_rbac_014_s1*.py`. Design: Reports\RBAC (`RBAC-014-R2-*`). Decision: `DEC-RBAC-014-R2`.
- Stores who teaches what. It opens no student record; that is stage S2 onward.
- **S2 must** count only rows with status `ACTIVE`, dates covering today, and a holder who is still active staff of the School (`staff_active`): suspending a member or removing their last School role leaves rows in place.
- **Before UAT:** existing Principal roles do not hold `teaching_assignment.manage`; a Trust Super Admin must add it (with `.view`) to the role, or a `SCHOOL_PRINCIPAL` template change must be separately authorized.
- The seven operations are temporary entries in `web/tests/contract/uncovered-operations.json` (Product Owner, 23 December 2026). `RBAC-014-R2-S8` removes each one when its client call is implemented and verified. Contract test: 480 passed.
- Next: independent acceptance, then authorization for activation and for S2.

## RBAC-014-R2-S2..S7 — Teacher access, exceptions and contact privacy (23 December 2026, candidate)

- Code: `backend/app/teaching/{access,restrictions,views,exceptions,contacts,marks}.py`, `app/api/teacher_views.py`, gate in `app/students/_scope.py`, migrations `0049`, `0050`. Tests: `test_rbac_014_s2_s7.py`, `test_rbac_014_s5_s6_migration.py`.
- A teacher view comes from an assignment or record `ALLOW`, never from a role permission; existing endpoints are not opened.
- History eligibility: active staff with a teaching assignment that has started, was not ended or cancelled by anyone, and ran into the period that began with the School's most recently ended academic year. A year change or a gap between assignments does not cut access. Back-entries and assignments ended by an administrator do not count.
- A record `DENY` is enforced in the student gate. Operations that cannot be confined refuse the restricted person.
- Guardian contacts reach teachers only after the School records its review. A restriction follows the person for that student across all of their relationships. The student importer, import results and guardian export carry no contact details.
- A restricted person gets `403` `RECORD_RESTRICTION_FAIL_CLOSED` from School-wide student operations (reports, exports, imports, people list, create student, duplicate, matching, promotion, transfer and privacy queues, configuration lists).
- No Examination, Attendance or Behaviour module exists. S7 is a contract with tests only.
- The fifteen operations are temporary entries in `web/tests/contract/uncovered-operations.json` (Product Owner, 23 December 2026), owed by `RBAC-014-R2-S8`. Contract test: 480 passed.
- Pending: independent acceptance, activation, frontend (`S8`).

## SCH-014-FE-IMPL-001 - School approval rules and delegation (24 December 2026, developer-verified)

- **School Settings, Approval rules:** School rules are created, activated and retired; capacity rules send the fixed permissions `academic.manage` and `academic_capacity.approve`; "Allow delegation" is offered for capacity rules; a mandatory Trust rule is explained and Trust rules are read-only.
- **School Settings, Approval delegation:** new tab. Dated, School-scoped grants to a named colleague, status with reasons, early revocation; Trust-wide delegations are read-only. Shared pieces are in `web/src/components/delegations/` for reuse by `RBAC-016` and `RBAC-029`.
- **Approval detail:** decision buttons follow the server's `may_decide`, `may_approve` and `may_reject`; one Approve performs both stages; an interrupted completion shows "Approved, not yet completed".
- **Browser journey:** `web/e2e/approval-delegation.spec.ts` with `seed-approval-delegation.py`.
- **Supported operation:** seat capacity approval is the only approval a School can create or preview. Rules of other kinds recorded earlier are still listed and can be managed.
- **Independent assessment:** `SCH-014-INDEPENDENT-ASSESSMENT-001` passed AC-01 to AC-10 on the candidate before the corrections; the corrections are developer-verified only.
- **Accepted limitations:** approval history and requester show user numbers; a Trust-wide grantor outside the School's staff shows as a member number; an expired approved request must be rejected before it can be submitted again; no existing role on `school_erp_dev` holds the permission added by `0051`; scheduled and unverifiable delegation states, the conflict reload and the self-approval wording are covered by component tests only.
- **Acceptance (24 December 2026):** Full CI #7 (run `51575368088`: 3,034 Backend database tests and 1,157 Frontend tests passed) and Recovery CI #3 (run `51575373296`) both succeeded on attempt 1 on commit `fb962a4`. The Product Owner accepted `SCH-014` as Completed. The accepted limitations above remain.
