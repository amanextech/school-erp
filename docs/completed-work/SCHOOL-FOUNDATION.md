# School Foundation — Implementation Record

## A. Module Overview
- **Purpose:** Standalone-school onboarding, Trust-linked schools, physical campuses, dated school–campus assignments, and school-scoped authorization (`003-A-02`–`05`, `004-A-02`, `004-F`).
- **Scope Boundary:** Covers shared school/campus identity and onboarding only. Configurable academic hierarchies (academic levels, departments, classes, sections, streams, CBSE/CISCE/GSEB templates, progression rules) are **approved future scope** not yet implemented.

## B. Current Implementation Summary
- **Implemented & Verified:** `School`, `Campus`, `SchoolCampusAssignment`, `Organization.organization_type` (`TRUST` vs. `STANDALONE_SCHOOL`), `onboarding_status` (`0018`, `0019`), `POST /api/v1/organizations/standalone-school` (idempotent via `Idempotency-Key` / `onboarding_key`), `GET/POST /api/v1/organizations/{id}/schools`, `GET/PATCH /api/v1/organizations/{id}/schools/{school_id}`, read-only `GET /api/v1/organizations/{id}/schools/{school_id}/campuses` and `.../campuses/{campus_id}`, school-scoped `Access` filtering, least-privilege `TrustShell` (`DEF-P3-001`: School-scoped roles lacking `organization.view` can open authorized School views), permission-aware School `<Select>` (`OBS-P3-001`: replaces manual `School ID` entry during staff invitations and role assignments), Principal-to-staff invitation & role management (`QA-P3-001`/`QA-P3-003`), and Next.js `/trusts/onboard-school` + `/trusts/[trustId]/schools` UI.
- **Internal Service-Only (No HTTP API or UI Exposed Yet):** `create_campus` and `assign_campus` exist as internal repository/service functions (`backend/app/organizations/service.py`) and database tables, **not** as HTTP endpoints or UI workflows.
- **Remaining Development:** Campus creation HTTP APIs and UI; School–Campus assignment HTTP APIs and UI; Principal operational Campus updates; remaining School settings; academic years; academic levels and departments; classes, sections and streams; editable CBSE/CISCE/GSEB board templates; academic progression; historical academic configuration preservation; and School-level context in the application bar for schools inside a Trust.

## C. Capability-Level Status Matrix

| Capability | Database | Backend | Frontend | Unit Tests | Integration Tests | Browser Acceptance | Runtime Readiness | Owner Acceptance | Overall Status |
|---|---|---|---|---|---|---|---|---|---|
| Standalone-School Onboarding | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`) | VERIFIED (disposable) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Trust-Linked Schools & Campuses (Read) | IMPLEMENTED | IMPLEMENTED (schools CRUD + campuses `GET`) | IMPLEMENTED (schools + authorized selector; campuses read-only) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED (`QA-P3-001` Alpha/Beta Campus isolation) | VERIFIED (disposable) | Accepted for implemented read/school scope (`FOUNDATION-REGRESSION-REMEDIATION-001`) | **IMPLEMENTED (Read / School)** |
| Campus Write APIs/UI (`create_campus` / `assign_campus` / Principal updates) | IMPLEMENTED (schema) | SERVICE-ONLY (no HTTP API) | NOT STARTED | VERIFIED (service/DB) | VERIFIED (service/DB) | N/A (not exposed) | NOT EXPOSED | Pending remaining School Foundation | **PARTIALLY IMPLEMENTED** |
| School-Scoped Permissions & Least-Privilege Shell | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED (`DEF-P3-001` `TrustShell` + `OBS-P3-001` selector) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED (`phase3-regression`, `phase4-security`, `closure-verification`) | VERIFIED (disposable) | Accepted for dev (`FOUNDATION-REGRESSION-REMEDIATION-001`) | **IMPLEMENTED** |
| Academic Structure & Board Templates | NOT STARTED | NOT STARTED | NOT STARTED | NOT TESTED | NOT TESTED | NOT TESTED | NOT IMPLEMENTED | N/A (not built) | **NOT STARTED** |

## D. Database Implementation
- **Tables:** `school` (composite UK `(organization_id, id)`, `school_code`, `status`), `campus` (`campus_code`, `address_json`), `school_campus_assignment` (dated assignment; overlapping periods prevented by `service.assign_campus`), `organization` (`organization_type`, `onboarding_status`, `onboarding_key`, single-school enforcement for `STANDALONE_SCHOOL` in migration `0019`).
- **Privileges:** `school_erp_app` holds `INSERT` and column-scoped `UPDATE` on `school`, `campus`, `school_campus_assignment`.

## E. Backend Implementation
- **API (`backend/app/api/organizations.py`):** `POST /organizations/standalone-school`, `GET /organizations/{id}/schools`, `POST /organizations/{id}/schools`, `GET /organizations/{id}/schools/{school_id}`.
- **Services (`backend/app/organizations/`):** `onboarding.py` (`onboard_standalone_school`), `schools.py`, `service.py` (`assign_campus`), `repository.py` (`_schools`, `_campuses` using `access.school_filter()`).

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

- **`FOUNDATION-REGRESSION-REMEDIATION-001` (2026-12-14, Antigravity, accepted by Technical Architect for continued development):** Verified least-privilege `TrustShell` (`DEF-P3-001`: School-scoped user without `organization.view` accesses School views while `GET /organizations/{id}` returns `403`), authorized School `<Select>` (`OBS-P3-001`), Principal-to-staff invitation & role assignment (`QA-P3-003` in `phase3-regression.spec.ts` `3/3`), and Alpha/Beta School Campus isolation (`Seed North Campus` vs `Seed South Campus` in `closure-verification.spec.ts` `QA-P3-001`).

## I. Outstanding Gaps and Limitations
- **Remaining School Foundation Development (do not mark complete prematurely):**
  - Campus creation HTTP APIs and UI (`create_campus` is currently internal service-only).
  - School–Campus assignment HTTP APIs and UI (`assign_campus` is currently internal service-only).
  - Principal operational Campus updates.
  - Remaining School settings.
  - Academic years.
  - Academic levels and departments.
  - Classes, sections and streams.
  - Editable CBSE, CISCE and GSEB board templates (starting configurations, never rigid hierarchies).
  - Academic progression rules.
  - Historical academic configuration preservation (enrollment, admission, fee, and academic records).
  - School-level context in the application bar for schools inside a Trust ([BRAND-GUIDELINES.md](../BRAND-GUIDELINES.md) §5).
- **Open Risk:** `RISK-002-B` includes a historical intermittent `AccessDenied campus.manage` fixture failure (`FOUNDATION-RISKS-AND-INCIDENTS.md`).

## J. Dependencies and Next Work
- **Completed Prerequisite:** Platform Administration (`PLAT-001`–`040`) and `FOUNDATION-REGRESSION-REMEDIATION-001` are completed and accepted for continued development.
- **Next Approved Milestone:** Remaining School Foundation implementation (above), following Product Owner manual Git checkpoint on `main`.

## K. Relevant Milestone History
See [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) (`FOUNDATION-FIX-001`, `DB-MIGRATION-001`, `FOUNDATION-REGRESSION-REMEDIATION-001`).

## L. Maintenance Metadata
- **Last Updated:** 2026-12-14 | **Last Activity:** `PRE-COMMIT-DOCUMENTATION-RECONCILIATION-001` (`FOUNDATION-REGRESSION-REMEDIATION-001`: `DEF-P3-001`, `OBS-P3-001`, `QA-P3-001`/`003`; Campus write APIs/UI explicitly recorded as remaining) | **Baseline:** `db02d1fd` + uncommitted | **Workstream:** School Foundation
