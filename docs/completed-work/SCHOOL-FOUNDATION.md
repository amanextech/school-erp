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
| **Implemented** | Database and Backend for `SCH-001`–`SCH-035` (tracker: `SCH-014`, `SCH-024`, `SCH-027` Backend still marked Pending). Migrations `0029`–`0035` are candidates. |
| **Verified** | On disposable MariaDB only. The last full Backend suite (`2,041` passed) predates later changes; later changes were verified by focused selections (§H). |
| **Persistently activated** | Through `0028` only. `0029`–`0035` are **not** activated. |
| **Accepted** | As before (`SCH-015` `R1` technical closure). The residual remediation, the `SCH-015`/`024`/`027` corrections, the authorization clock and the two `0035` corrections await acceptance. The Stage 6 milestone is **not** accepted. |
| **Production ready** | **No.** See §I. |

Git: `HEAD` `61138fc` contains the School Foundation work up to `0034` and the residual remediation. The `SCH-015`/`024`/`027` corrections, the authorization clock, `0035`, the later corrections and this documentation pass are **uncommitted**.

## A2. Tracker status of the 35 activities (read-only, 16 December 2026)

`C` = Completed, `P` = Pending, as the Product Owner's workbook reads today. The workbook was **not** modified. Totals: **Database 35/35, Backend 32/35, Frontend 4/35** (71 of 105). A tracker "Completed" is neither acceptance nor persistent activation.

| Activity | Name | DB | BE | FE | Migration state and open points | Recommended tracker change |
|---|---|---|---|---|---|---|
| SCH-001 | Schools under a Trust | C | C | C | Persistent 0028 | None |
| SCH-002 | School registration and setup | C | C | P | Persistent 0028 | None |
| SCH-003 | School profile and contact details | C | C | C | Persistent 0028 | None |
| SCH-004 | School activation/deactivation | C | C | P | Lifecycle candidate 0029; inactive-School enforcement verified | None |
| SCH-005 | School Admin management | C | C | C | Persistent 0028 | None |
| SCH-006 | Principal management permissions | C | C | C | Principal default permissions undecided (F-46 / L-1) | None |
| SCH-007 | Campus records | C | C | P | 0026 | None |
| SCH-008 | School–Campus assignments | C | C | P | 0026–0028 | None |
| SCH-009 | Campus assignment management APIs | C | C | P | 0026–0028 | None |
| SCH-010 | Academic board selection and templates | C | C | P | 0028 | None |
| SCH-011 | Academic years and calendars | C | C | P | 0028; draft-year calendar entries: decision open | None |
| SCH-012 | Academic levels, classes, sections and streams | C | C | P | 0028 | None |
| SCH-013 | Class progression and promotion rules | C | C | P | Candidate 0029 | None |
| SCH-014 | School-specific approval policies and settings | C | P | P | Candidate 0029; L-3 and L-4 open | Backend: keep Pending until L-3/L-4 are decided |
| SCH-015 | School data access & administrative workflows | C | C | P | Boundary remediation verified (SCH-015/F-33); acceptance of that pass pending | None |
| SCH-016 | Historic school–campus assignment lifecycle | C | C | P | 0026–0028 | None |
| SCH-017 | School departments, streams and editable academic units | C | C | P | 0028; hierarchy guards added (SCH-024/F-31) | None |
| SCH-018 | Academic configuration history and effective dates | C | C | P | 0028 | None |
| SCH-019 | School timezone and local calendar settings | C | C | P | 0026–0028; L-4 | None |
| SCH-020 | School policies and legally scoped precedence | C | C | P | Candidate 0029; L-4; RISK-SF-001/002 | None |
| SCH-021 | School Statutory & Regulatory Profile | C | C | P | Candidate 0030 | None |
| SCH-022 | Board Affiliation & Recognition History | C | C | P | Candidate 0030 | None |
| SCH-023 | Medium of Instruction & Language Configuration | C | C | P | Candidate 0032 | None |
| SCH-024 | Subject Master & Curriculum Configuration | C | P | P | Candidate 0032; F-31 correction verified | Backend: ready to mark Completed |
| SCH-025 | Campus Buildings, Rooms & Facilities Management | C | C | P | Candidate 0033 | None |
| SCH-026 | Academic Capacity & Seat Planning | C | C | P | Candidate 0033; RISK-SF-001, G-6 | None |
| SCH-027 | School Working Patterns, Shifts & Calendar Configuration | C | P | P | Candidate 0032; history corrections verified; L-4, RISK-SF-002 | Backend: ready to mark Completed once L-4 and the draft-year question are decided |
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
- **CANDIDATE — implemented and verified as reported by the implementation agent, awaiting Technical Architect acceptance (`SCHOOL-FOUNDATION-005`, DB & Backend, `0029` not activated):** *(The design details below are proposed engineering choices until accepted. Agent-reported evidence: `259/259` unit and structural tests and `686/686` focused disposable MariaDB tests. The runs may overlap and are not a unique-test count.)*
  - `SCH-020` (`app/policies/`): `PolicyDefinition` (6 starter definitions, including `SYSTEM_ONLY` `security.audit_trail_required` and non-mandatory `legal.student_record_retention_years`), `PolicyVersion` (versioned, effective-dated, `scope_key` computed uniqueness, `VERIFIED` guard for mandatory `LEGAL` rules, 6-tier deterministic precedence `SYSTEM_MANDATORY -> MANDATORY_LEGAL -> TRUST_MANDATORY -> SCHOOL_OVERRIDE -> TRUST_DEFAULT -> SYSTEM_DEFAULT`).
  - `SCH-014` (`app/policies/`, `app/approvals/`): typed `SchoolSetting` (effective-dated, Trust inheritance/non-overridable guard) and configurable `ApprovalPolicyRule` (`0` seeded by default, `DRAFT -> ACTIVE -> RETIRED`, integrated into `create_approval_request` with separation-of-duties and workspace isolation).
  - `SCH-013` (`app/academics/`): `AcademicProgressionRule` (`PROMOTE`, `GRADUATE`, `RETAIN`, `ALTERNATIVE_PATHWAY`, contradiction guard on active default `PROMOTE`, cross-config/inactive-target refusal, read-only `resolve_progression_for_user` preview).
  - `SCH-004` & `SCH-015` (`app/organizations/service.py`, `app/authz/workspaces.py`, `app/academics/service.py`): explicit `transition_school_lifecycle` (`POST /schools/{school_id}/lifecycle` with `reason`, `expected_row_version`, `school.deactivated`/`school.reactivated` audit events), `INACTIVE` School workspace permission stripping to `.view` only (`select_workspace_context`), and active-School guards on School operational mutations while preserving historical `.view` reads.
  - Candidate migration `0029_school_foundation_completion.py` (`5` new tables, `4` new permissions `academic_progression.manage`, `policy.view`, `policy.manage`, `approval_policy.manage` granted only to `TENANT_SUPER_ADMIN`, downgrade refusal on customer data/custom grants; `65` total tables, `29` permissions).
- **Persistent Migrations (`0026`, `0027`, `0028`):** `0026`, `0027`, and `0028` (`0028_academic_foundation.py`, activated 15 December 2026 under `SCHOOL-FOUNDATION-004-R2`) are activated on `school_erp_dev` (`60` tables, `25` permissions, `56` `school_erp_dev` grants, `3` starter boards/templates/versions, `alembic check` clean, pre/post backups & disposable restores verified; legacy `school_erp_test` untouched at `0019`). Candidate migration `0029` awaits Product Owner activation. Note: existing ordinary QA School Administrators require explicit permission grants when ready; School-owned role assignment scope is enforced at the application layer (`authz/service.py`, `members.py`); Governing Principal cardinality remains a pending Product Owner decision.
- **Remaining Development** (position of 16 December 2026): milestone acceptance and controlled activation of `0029`–`0035`; consolidated Frontend integration and `web/tests/contract/openapi.json` synchronization; deferred School-level privacy-request ownership and permanent School closure; School context in the application bar for Schools inside a Trust. See §A1, §I and §J.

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

## C. Capability-Level Status Matrix

| Capability | Database | Backend | Frontend | Unit Tests | Integration Tests | Browser Acceptance | Runtime Readiness | Owner Acceptance | Overall Status |
|---|---|---|---|---|---|---|---|---|---|
| Standalone-School Onboarding | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`) | VERIFIED (disposable) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Trust-Linked Schools & Campuses (Read) | IMPLEMENTED | IMPLEMENTED (schools CRUD + campuses `GET`) | IMPLEMENTED (schools + authorized selector; campuses read-only) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED (`QA-P3-001` Alpha/Beta Campus isolation) | VERIFIED (disposable) | Accepted for implemented read/school scope (`FOUNDATION-REGRESSION-REMEDIATION-001`) | **IMPLEMENTED (Read / School)** |
| Campus Records (`SCH-007`: Principal & Trust CRUD + Shared-Campus Authority) | IMPLEMENTED (`0026`, activated) | IMPLEMENTED (Principal exclusive & `campus.manage_shared` + Trust CRUD) | PARTIAL (School read-only; write UI pending) | VERIFIED FOR TESTED SCOPE | VERIFIED (`test_org_campus.py`, `test_org_campus_api.py`, `test_authority_alignment_001.py`) | N/A (new APIs) | VERIFIED (disposable) | Pending milestone acceptance (`0026` activated) | **IMPLEMENTED (DB & Backend)** |
| School–Campus Assignments & Historical Lifecycle (`SCH-008`, `SCH-009`, `SCH-016`) | IMPLEMENTED | IMPLEMENTED (Principal & Trust `assign`, `end`, `cancel`, per-School `timeframe`/`as_of`) | NOT STARTED (consolidated Frontend pass) | VERIFIED FOR TESTED SCOPE | VERIFIED (`test_org_assignments.py`, `test_org_campus_api.py`, `test_authority_alignment_001.py`) | N/A (new APIs) | VERIFIED (disposable) | Pending milestone acceptance | **IMPLEMENTED (DB & Backend)** |
| School Timezone & Local Calendar (`SCH-019`) | IMPLEMENTED (`0026`, activated: nullable `school.timezone`) | IMPLEMENTED (dynamic inheritance, set/clear override, per-School `local_date_for_timezone`) | NOT STARTED | VERIFIED (`test_school_foundation_003_unit.py`) | VERIFIED (`test_authority_alignment_001.py`) | N/A | VERIFIED (disposable `0026`) | Pending milestone acceptance (`0026` activated) | **IMPLEMENTED (DB & Backend)** |
| School-Scoped Permissions & Least-Privilege Shell | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED (`DEF-P3-001` `TrustShell` + `OBS-P3-001` selector) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED (`phase3-regression`, `phase4-security`, `closure-verification`) | VERIFIED (disposable) | Accepted for dev (`FOUNDATION-REGRESSION-REMEDIATION-001`) | **IMPLEMENTED** |
| Academic Structure, Board Templates, Years/Terms/Calendars, Departments/Streams, Configuration History (`SCH-010`, `SCH-011`, `SCH-012`, `SCH-017`, `SCH-018`) | IMPLEMENTED (`0028`, activated) | IMPLEMENTED | NOT STARTED (Stage 9) | VERIFIED FOR TESTED SCOPE | VERIFIED (`SCHOOL-FOUNDATION-004` `R1` `646/646` disposable) | N/A | VERIFIED (persistent `0028` activation) | Pending milestone acceptance | **IMPLEMENTED (DB & Backend)** |
| School Lifecycle (`SCH-004`), Progression (`SCH-013`), Settings & Approval Rules (`SCH-014`), Policies & Precedence (`SCH-020`) | CANDIDATE (`0029`, not activated; held until Stage 6, `MIG-02`) | CANDIDATE | NOT STARTED | Reported `259/259` | Reported `686/686` | N/A | Rehearsal reported PASS | **Pending** (capacity and calendar ownership checks) | **CANDIDATE** |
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

**No full-suite run exists on the final source.** No Frontend or browser verification of these capabilities exists.

## I. Outstanding Gaps and Limitations

**Before persistent activation** (procedure: [ENGINEERING-STANDARDS.md](../ENGINEERING-STANDARDS.md) §6A.8)
- Independent acceptance of the two `0035` corrections; acceptance of the other 16 December passes.
- Closure or classification of confirmed actionable defects under the zero-known-defect rule.
- Acceptance of the expanded School Foundation milestone (`MIG-02`); `RISK-SF-001` and `RISK-SF-002` are still open in the records.
- Explicit Product Owner approval; a fresh backup if `school_erp_dev` has changed since 16 December 19:26.
- Recommended: commit the uncommitted work first, because an activated migration must not change.

**Product Owner decisions open** (none approved)

| Ref | Question |
|---|---|
| L-1 (`F-46`) | Default Principal permissions |
| L-2 | A person with only an ended School appointment is still assigned to that School by the `0031` backfill (no effect on current dev data) |
| L-3 | May a School approval rule override a Trust rule? Today it does. Options: keep; a "mandatory" flag (new revision); refuse the School rule |
| L-4 | Backdating is refused; how is history recorded at onboarding? |
| L-5 | Accept the `0026` downgrade limitation (restore from backup) |
| — | Should a draft year's calendar entries affect real dates? (today: yes) |
| — | Should an open-ended Campus working pattern apply again when the Campus is reassigned? |
| — | Should retiring a subject affect its offerings? |

Earlier open decisions stand: `G-2`–`G-7`, Governing Principal cardinality, School-level privacy ownership, permanent School closure, board-template validation, mandatory regulatory documents.

**Known functional limitations (backlog)**
- A scheduled future retirement cannot be brought forward.
- A draft pattern or shift cannot have its end date, Campus or year cleared (retire and recreate).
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
3. Acceptance of the School Foundation Database and Backend milestone (Stage 6), then consolidated activation of `0029`–`0035` (§6A.8).
4. Expanded Trust Foundation (`TRUST-015`–`019`, Stages 7–8), then the consolidated Foundation Frontend (Stage 9, starting with `web/tests/contract/openapi.json` synchronization) and final acceptance (Stage 10).
- **Cross-module dependencies:** `OPS-003` durable jobs are not implemented. Admissions, Student Management and Fees are not started.

## K. Relevant Milestone History
See [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) (`FOUNDATION-FIX-001`, `DB-MIGRATION-001`, `FOUNDATION-REGRESSION-REMEDIATION-001`).

## L. Maintenance Metadata
- **Last Updated:** 2026-12-16 | **Last Activity:** documentation reconciliation of the 16 December Database and Backend work | **Baseline:** `61138fc` + uncommitted | **Workstream:** School Foundation
