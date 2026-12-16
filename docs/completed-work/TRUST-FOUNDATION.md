# Trust Foundation — Implementation Record

## A. Module Overview
- **Purpose:** Multi-tenant organization/Trust lifecycle, organization memberships, configurable RBAC roles & permissions, verified-email administrator/staff invitations, administrator recovery, support-access grants, and shared approval infrastructure (`TRUST-001`–`014`).
- **MVP activity inventory (revised 15 December 2026, `PRODUCT-SCOPE-REVISION-001`):** 19 activities.
  - `TRUST-001`–`TRUST-014`: implemented, with accepted development scope as recorded below.
  - `TRUST-015`–`TRUST-019`: approved scope, **NOT STARTED**.
  - `TRUST-020`–`TRUST-022`: deferred, outside the MVP.

  Authoritative functional scope: [PRODUCT-SCOPE.md — Foundation MVP Scope](../PRODUCT-SCOPE.md#foundation-mvp-scope--revised-15-december-2026-product-scope-revision-001).
- **Approved Scope & Decisions:** `ADR-001`, `ADR-002`, `ADR-003`, `ADR-005`, `003-A-01`, `003-B-01`–`003-B-05`, `004-F-01`–`004-F-08` ([ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md)).

## B. Current Implementation Summary
- **Implemented:** Organization CRUD & activate/deactivate, `TENANT_SUPER_ADMIN` system role, custom role creation/updates/assignments, delegation ceiling & self-escalation guards, verified-email `UserInvitation` flow (`FOUNDATION-FIX-002`, migration `0020`), `SupportAccessGrant` (max 7 days), `ApprovalRequest`/`ApprovalDecision` infrastructure (`0018`, with populated status & effective-expiry read verification in `OBS-P3-002`), sole-administrator `RESTORE_ADMINISTRATOR` & `REPLACE_ADMINISTRATOR` recovery execution (`0025`, `QA-P2-001C`), institutional privacy handler queue (`/trusts/[trustId]/privacy-requests`, `PRIVACY-001-FE-03-FE-04`, `QA-P3-002`), permission-aware School selector for invitations and role assignments (`OBS-P3-001`), least-privilege `TrustShell` (`DEF-P3-001`), and full Next.js `/trusts/*` UI.
- **Least-privilege `TrustShell` (`DEF-P3-001`, `FOUNDATION-REGRESSION-REMEDIATION-001`):** `TrustShell` (`web/src/components/trusts/trust-shell.tsx`) no longer unconditionally requires `GET /api/v1/organizations/{trustId}` (`403`) for School-scoped users who hold `school.view` without `organization.view`; it synthesizes minimal `Organization` header metadata from the verified `/auth/me` `membership` without broadening permissions or weakening Backend `403` isolation.
- **Permission-aware School selector (`OBS-P3-001`, `FOUNDATION-REGRESSION-REMEDIATION-001`):** `ScopeFields` in `web/src/components/trusts/access-forms.tsx` replaces manual numeric `School ID` input with an authorized School `<Select>` displaying `display_name` values for invitations and role assignments.
- **Incomplete / Pending:** **Zero production approval policies are registered** (the approval engine is verified by populated disposable fixtures only); `add_member`/`new_member` service-level placeholder helpers remain internal-only; support grants remain enforced over HTTP on `GET /organizations/{id}` only.

## C. Capability-Level Status Matrix

| Capability | Database | Backend | Frontend | Unit Tests | Integration Tests | Browser Acceptance | Runtime Readiness | Owner Acceptance | Overall Status |
|---|---|---|---|---|---|---|---|---|---|
| Organization & Trust Lifecycle | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`) | VERIFIED (disposable) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Memberships, Roles & Permissions | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (UI + API-layer denials) | VERIFIED (denials) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Verified-Email Invitations (`RISK-003`) | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (Super Admin + staff) | VERIFIED (dev, capture delivery) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Support-Access Grants | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED (customer side) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | PARTIALLY VERIFIED (grant/withdraw in UI; use API-layer, `GET /organizations/{id}` only) | VERIFIED FOR TESTED SCOPE | ACCEPTED for delivered scope (`GET /organizations/{id}` only) | **IMPLEMENTED** |
| Shared Approval Infrastructure | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED WITH FIXTURES (`OBS-P3-002` 6 statuses + effective expiry) | PARTIAL (0 prod policies) | PENDING REVIEW | **PARTIALLY IMPLEMENTED** |
| Sole-Admin Recovery Execution | IMPLEMENTED (`0025`) | IMPLEMENTED (`0025`) | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED (`test_sole_admin_recovery` `26/26`) | VERIFIED (`QA-P2-001C` `RESTORE` & `REPLACE`) | VERIFIED (disposable) | Accepted for dev (`FOUNDATION-REGRESSION-REMEDIATION-001`) | **IMPLEMENTED** |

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
- **`FOUNDATION-REGRESSION-REMEDIATION-001` (2026-12-14, Antigravity, accepted by Technical Architect for continued development):**
  - **Cross-Workspace & Tenant Isolation (`phase3-regression.spec.ts` `3/3`, `phase4-security.spec.ts` `2/2`, `remediation-001.spec.ts` `REM-03`, `closure-verification.spec.ts` `6/6`):** Verified two-Trust isolation, sibling-School isolation, least-privilege `TrustShell` (`DEF-P3-001`: School-scoped user without `organization.view` renders authorized School workspace while `GET /organizations/{id}` remains `403`), permission-aware School `<Select>` (`OBS-P3-001`), institutional privacy handler queue status transitions (`QA-P3-002`), populated 6-status Approval Requests with effective `EXPIRED` calculation (`OBS-P3-002`), and 2-operator `RESTORE_ADMINISTRATOR` / `REPLACE_ADMINISTRATOR` recovery (`QA-P2-001C`).
  - **Backend focused verification:** `tests/test_foundation_fix_002.py` (suspended-issuer `AccessDenied` alignment), `tests/test_org_boundaries.py`, and `tests/test_suspension_review.py` passed in focused `311/311` run; `tests/test_sole_admin_recovery.py` passed `26/26` on `0025`.

## I. Outstanding Gaps and Limitations
- **Not Implemented:** Production approval policies (`approval_policy` registry is empty); `add_member`/`new_member` internal-only helpers.
- **Support grants (implemented vs future):** implemented — customer-side grant/withdrawal, 7-day maximum, grant-bound enforcement on `GET /organizations/{id}`. Future (Platform Administration) — enforcement on further routes and an operator-side screen for working under a grant.
- **Open Risks:** `RISK-001`, `RISK-002-B` (unchanged; not resolved by passing runs).

## J. Dependencies and Next Work
- Production approval policies will be registered per business module (`Admissions`, `Students`, `Fees`).
- **Sequence (`PSR-02`):** School Foundation is completed and accepted first (Stages 0–6, [SCHOOL-FOUNDATION.md](SCHOOL-FOUNDATION.md)). Expanded Trust Foundation then follows (Stage 7) with its independent assessment (Stage 8), then the consolidated Frontend (Stage 9) ([IMPLEMENTATION-ROADMAP.md](../IMPLEMENTATION-ROADMAP.md#foundation-development-sequence--revised-15-december-2026-product-scope-revision-001)).
- **Planned expanded activities (PLANNED; nothing implemented). Each reuses School Foundation shared infrastructure, with no duplicates:**

| Activity | Reuses (established in School Foundation) | Notes |
|---|---|---|
| `TRUST-015` Legal Entity & Registration Profile | Typed institutional identifiers (`SCH-021`, Stage 1) | Extends `organization`; no duplicate identity; identifiers only where applicable (PAN, TAN, GSTIN) |
| `TRUST-016` Trustees & Governing Body Register | Institutional body/appointment model (`SCH-028`, Stage 1) | **No permission effect** (`PSR-04`); data minimization pending `G-5` |
| `TRUST-017` Institutional Documents & Compliance Register | Private document service (`SCH-029`, Stage 2; `OPS-006`) | Separate business acceptance from `SCH-029` (`PSR-03`); retention pending `OPS-008` |
| `TRUST-018` Trust-Wide Master Configuration & Templates | Academic template, cloning, policy and settings infrastructure (`0028`, candidate `0029`, `SCH-024`, `SCH-032`) | Copy-on-adoption preferred; never silently overwrites School configuration |
| `TRUST-019` Trust Branding & Official Institutional Identity | Branding architecture (`SCH-030`, Stage 2) | Branding reach pending `G-3`; VEENAKSHARA product branding unchanged |

- **Deferred (not MVP):**
  - `TRUST-020` Trust-Level Institutional Overview & Reporting Dashboard.
  - `TRUST-021` Governance Meetings, Resolutions & Action Tracking.
  - `TRUST-022` Institutional Ownership & Organizational Restructuring. Ownership transfers between tenants need separate architectural, legal, authorization and migration approval.

## K. Relevant Milestone History
See [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) (`TRUST-001`–`014`, `FOUNDATION-FIX-002`, `AUTH-JOURNEY-002`, `TRUST-ACCEPTANCE-001`, `FOUNDATION-CLOSURE-002`, `PLATFORM-AUDIT-REMEDIATION-001`, `FOUNDATION-REGRESSION-REMEDIATION-001`).

## L. Maintenance Metadata
- **Last Updated:** 2026-12-15 | **Last Activity:** `PRODUCT-SCOPE-REVISION-001` (documentation: 19-activity scope, planned `TRUST-015`–`019`, deferred `TRUST-020`–`022`). Previous: `PRE-COMMIT-DOCUMENTATION-RECONCILIATION-001` (`FOUNDATION-REGRESSION-REMEDIATION-001` accepted for continued development: `DEF-P3-001`, `OBS-P3-001`, `OBS-P3-002`, `QA-P3-002`, `QA-P2-001C`) | **Baseline:** `db02d1fd` + uncommitted | **Workstream:** Trust Foundation
