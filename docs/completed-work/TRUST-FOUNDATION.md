# Trust Foundation — Implementation Record

## A. Module Overview
- **Purpose:** Multi-tenant organization/Trust lifecycle, organization memberships, configurable RBAC roles & permissions, verified-email administrator/staff invitations, administrator recovery, support-access grants, and shared approval infrastructure (`TRUST-001`–`014`).
- **Approved Scope & Decisions:** `ADR-001`, `ADR-002`, `ADR-003`, `ADR-005`, `003-A-01`, `003-B-01`–`003-B-05`, `004-F-01`–`004-F-08` ([ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md)).

## B. Current Implementation Summary
- **Implemented:** Organization CRUD & activate/deactivate, `TENANT_SUPER_ADMIN` system role, custom role creation/updates/assignments, delegation ceiling & self-escalation guards, verified-email `UserInvitation` flow (`FOUNDATION-FIX-002`, migration `0020`), `SupportAccessGrant` (max 7 days), `ApprovalRequest`/`ApprovalDecision` infrastructure (`0018`), and full Next.js `/trusts/*` UI.
- **Browser-accepted (`TRUST-ACCEPTANCE-001`, `FOUNDATION-CLOSURE-002`):** the full journey — activated Platform Owner registers Trusts and appoints the first Super Administrator → the invitee registers with an email code, signs in and accepts from "My invitations" → creates schools, a school-scoped role and a staff invitation → the staff member registers, accepts and sees only the assigned school — plus denials, two-Trust isolation, standalone onboarding, support-grant enforcement and Trust deactivation/reactivation.
- **Development QA institution (`QA-SETUP-001`, 2026-12-11, persistent `school_erp_dev`, synthetic):** VEENAKSHARA QA Education Trust (organization 1) with VEENAKSHARA QA School (`QA-SCHOOL-01`, school 1), created through the supported owner → first Super Administrator → school/role/invitation journey. QA Trustee holds `TENANT_SUPER_ADMIN` Trust-wide; QA Principal holds the Trust-defined `SCHOOL_ADMINISTRATOR` role at school scope (there is no built-in school-administrator role). No student, guardian, admission or fee data. Details and credentials procedure: [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md) §J.
- **Fixed during acceptance:** the Trust "Schools" tab and screen required `school.view` for the **whole Trust**, so a user holding it only for one school (which the API honours) saw "Not available". `RequirePermission` now takes `anySchool`, `useAccess` exposes `canSomewhere`, and the Schools tab/screen open for a school-level holder; the server still limits the rows to that user's schools. Vitest cases added.
- **Incomplete / Pending:** **Zero production approval policies are registered** (the approval engine is verified by backend fixtures only; the browser run confirms the screen opens with no requests); school IDs are not shown in the Schools table, so the staff-invitation "School ID" must be known (read through the API in the acceptance run); `add_member`/`new_member` service-level placeholder helpers remain internal-only.

## C. Capability-Level Status Matrix

| Capability | Database | Backend | Frontend | Unit Tests | Integration Tests | Browser Acceptance | Runtime Readiness | Owner Acceptance | Overall Status |
|---|---|---|---|---|---|---|---|---|---|
| Organization & Trust Lifecycle | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`) | VERIFIED (disposable) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Memberships, Roles & Permissions | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (UI + API-layer denials) | VERIFIED (denials) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Verified-Email Invitations (`RISK-003`) | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (Super Admin + staff) | VERIFIED (dev, capture delivery) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Support-Access Grants | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED (customer side) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | PARTIALLY VERIFIED (grant/withdraw in UI; use API-layer, `GET /organizations/{id}` only) | VERIFIED FOR TESTED SCOPE | ACCEPTED for delivered scope (`GET /organizations/{id}` only) | **IMPLEMENTED** |
| Shared Approval Infrastructure | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | SCREEN ONLY (0 policies; engine by fixtures) | PARTIAL (0 policies) | PENDING REVIEW | **PARTIALLY IMPLEMENTED** |
| Sole-Admin Recovery Execution | IMPLEMENTED (case record) | PARTIALLY IMPLEMENTED | N/A | VERIFIED (case record) | VERIFIED (case record) | N/A | BLOCKED (identity verify) | PENDING REVIEW | **PARTIALLY IMPLEMENTED** |

## D. Database Implementation
- **Tables:** `organization`, `organization_membership`, `permission` (17 seeded codes), `role`, `role_permission`, `role_assignment`, `delegation_source`, `user_invitation` (`0020` nullable `invited_by_membership_id` + `invited_by_user_id`), `support_access_grant`, `support_access_grant_action`, `approval_request`, `approval_decision`, `audit_event`, `security_event`.
- **Constraints:** Composite FKs `(organization_id, id)` enforce tenant isolation across memberships, roles, schools, and invitations.

## E. Backend Implementation
- **API (`backend/app/api/organizations.py`, `auth.py`):** `/organizations/*` (create, list, get, patch, activate/deactivate, super-admins, members, invitations, permissions, roles, role-assignments, support-grants, approvals) and `/invitations/{check,mine,accept}`.
- **Services:** `backend/app/organizations/{service,members,roles,super_admins,repository}.py`, `backend/app/authz/{access,context,permissions,repository,service}.py`, `backend/app/approvals/{service,policy,models}.py`, `backend/app/platform/{support,recovery}.py`.
- **`RISK-003` Resolution:** `appoint_first_administrator` and member invitations create a `UserInvitation` only (no placeholder `UserAccount` or membership); acceptance requires the caller's `verified_email` to match `invited_email`.

## F. Frontend Implementation
- **Routes (`web/src/app/trusts/`):** `/trusts`, `/trusts/new`, `/trusts/platform`, `/trusts/[trustId]/{page,administrators,approvals,approvals/[requestId],assignments,roles,roles/new,roles/[roleId],staff,staff/[membershipId],support}`.
- **Guards:** `SessionGate` (`web/src/components/app-shell.tsx`), `RequirePermission` & `RequirePlatformOwner` (`web/src/components/trusts/require.tsx`).

## G. Security and Authorization
- `authz.access.resolve()` recalculates effective permissions from DB on every request; `lock_organization()` serializes permission changes (`exclusive=True`) vs. tenant operations (`exclusive=False`).
- Platform Operators cannot hold `OrganizationMembership`; tenant reads by operators require an active, time-bounded `SupportAccessGrant` (`X-Support-Grant-Id`).
- Refusals write to `security_event` (when actor is connected to org) or `platform_security_event` (`backend/app/audit/denials.py`).

## H. Verification Evidence
- **`TRUST-ACCEPTANCE-001` (2026-12-10, Claude, `FOUNDATION-CLOSURE-002`, run `d3ae30e9`):** Playwright/Edge on a disposable full stack (`web/e2e/trust.spec.ts`): owner activation; two Trusts registered and first Super Administrators appointed; standalone school onboarded; Super Administrator registers by email code, accepts, adds two schools, creates the "School Viewer" role, invites a staff member for one school; the staff member accepts and sees only that school (no "Add a school", no Roles tab). API-layer checks from the page: the other school, roles, school creation and the other Trust are refused (`403`, or `404` where the server does not disclose existence); the Trust-A administrator cannot read Trust B; support grant enforced on `GET /organizations/{id}` only while named, active and for its own Trust; Trust deactivation shows the inactive state and refuses changes, reactivation restores access.
- **`BRAND-001` (2026-12-10, Claude, run `b580895d`):** the 6 Trust specs re-ran unchanged on the rebranded UI (`18/18` overall); a brand spec also registered a Trust with a 70-character display name and a standalone school, and confirmed the application bar names only the signed-in user's authorized organization, follows organization switching and clears at sign-out.
- **Accepted backend evidence:** `FOUNDATION-CLOSURE-002-ACCEPT` full disposable suite `1,242` passed (`school-erp-verify-da71a059`).
- **`FOUNDATION-FIX-002` (agent-reported, 2026-12-10):** `backend/tests/test_foundation_fix_002.py` (`17` tests) + browser journeys on disposable stack verified `RISK-003` invitation flow.
- **`AUTH-JOURNEY-002` (2026-12-10, Antigravity):** Verified non-operator `e2e_user_beta` received empty `/organizations` (`total=0`) and `403` on `/organizations/1`, `POST /organizations`, and `PATCH /organizations/1`; full operator-to-Trust-creation E2E was **BLOCKED** by missing Platform Owner login.
- **Open Risks (`FOUNDATION-RISKS-AND-INCIDENTS.md`):** `RISK-001` (sole-admin recovery intermittent conflict) and `RISK-002-B` (intermittent `campus.manage` / `support_grant.view` fixture `AccessDenied`) remain `OPEN — MONITORING`.

## I. Outstanding Gaps and Limitations
- **Not Implemented:** Production approval policies (`approval_policy` registry is empty); identity verification & execution step for sole-admin recovery (`backend/README.md` L189–193); school IDs/names in the staff-invitation scope picker for Trust-wide administrators (they type a School ID).
- **Support grants (implemented vs future):** implemented — customer-side grant/withdrawal, 7-day maximum, grant-bound enforcement on `GET /organizations/{id}`. Future (Platform Administration) — enforcement on further routes and an operator-side screen for working under a grant.
- **Open Risks:** `RISK-001`, `RISK-002-B` (unchanged; not resolved by passing runs).

## J. Dependencies and Next Work
- Production approval policies will be registered per business module (`Admissions`, `Students`, `Fees`). Next foundation work: School Foundation (academic structure).

## K. Relevant Milestone History
See [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) (`TRUST-001`–`014`, `FOUNDATION-FIX-002`, `AUTH-JOURNEY-002`, `TRUST-ACCEPTANCE-001`, `FOUNDATION-CLOSURE-002`).

## L. Maintenance Metadata
- **Last Updated:** 2026-12-10 | **Last Activity:** `GIT-CHECKPOINT-002` reconciliation (accepted `TRUST-ACCEPTANCE-001`) | **Baseline:** `GIT-CHECKPOINT-002` commit on `main` (parent `1cb8fcc`) | **Workstream:** Trust Foundation
