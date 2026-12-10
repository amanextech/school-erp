# Platform Administration — Implementation Record

## A. Module Overview
- **Purpose:** Platform Operator bootstrap, platform role management (`PLATFORM_OWNER`, `PLATFORM_SUPPORT`, `PLATFORM_SECURITY`), platform-level organization lifecycle, first-administrator appointment, support-access grants, emergency suspension, and the planned `/platform` Control Center.
- **Approved Scope & Decisions:** `003-B-01`, `003-B-03`, `004-F-02` ([ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md)). Platform operators use the shared identity framework and must never hold tenant memberships.

## B. Current Implementation Summary
- **Implemented:** `PlatformOperator`, `PlatformRoleAssignment`, `PlatformBootstrap`, `SupportAccessGrant`, `EmergencySuspension`, `RecoveryCase`, CLI bootstrap/operator management (`app.platform.cli`), `require_platform_role` / `require_platform_owner`, `/auth/me` platform role resolution, and organization create/lifecycle/first-admin endpoints.
- **New in `OWNER-ACTIVATION-001` (`FOUNDATION-CLOSURE-002`, 2026-12-10):**
  1. **`activate-owner` CLI** (`python -m app.platform.cli activate-owner --user-id N --username U [--password-stdin]`): one-time sign-in credential for a bootstrapped owner. Hidden double prompt (or one stdin line for automation; a UTF-8 BOM from PowerShell pipes is stripped). Refuses: no tty and no `--password-stdin`, weak password, non-operator / inactive operator / no active `PLATFORM_OWNER` role, any tenant membership, existing credential, taken username. Hash is created by the application (no SQL insertion); `platform.owner_credentials_set` audit event without secrets. **Never marks the email verified.**
  2. **Activation gate:** an operator with **no verified email** is *pending*, whatever the sign-in method: `require_platform_role` refuses with `PLATFORM_ACTIVATION_PENDING`, `/auth/me` returns `platform_roles: []` and `platform_activation_pending: true`, and support grants are not honoured. Verifying the email in the app (`/account/contacts`) activates platform authority. Authority is never inferred from an email address or domain.
  3. **Session revocation:** `set_operator_status(..., INACTIVE)` and `revoke_operator_role()` revoke every active session of the operator in the same transaction (`auth_session.revoked_all`).
  4. **UI:** the existing `/trusts/platform` screen is reused (no `/platform` route was added). A pending owner sees "Verify your email to activate platform access" with a link to `/account/contacts`; after sign-in operators land on `/trusts/platform`.
- **Still not built (unchanged, deferred by the revised priority):** dedicated `/platform` Control Center route, `/api/v1/platform/*` read APIs (overview, operator directory, organization directory, audit/security feeds), institutional `/dashboard`, and an operator-side screen for working under a support grant.

## C. Capability-Level Status Matrix

| Capability | Database | Backend | Frontend | Unit Tests | Integration Tests | Browser Acceptance | Runtime Readiness | Owner Acceptance | Overall Status |
|---|---|---|---|---|---|---|---|---|---|
| Platform Operator Models & Roles | IMPLEMENTED | IMPLEMENTED | PARTIALLY IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | NOT TESTED | VERIFIED FOR TESTED SCOPE | PENDING REVIEW | **IMPLEMENTED** |
| CLI Bootstrap (`app.platform.cli`) | IMPLEMENTED | IMPLEMENTED | N/A | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED (disposable) | PENDING REVIEW | **IMPLEMENTED** |
| Owner Activation / Credential Setup (`activate-owner` + verified-email gate) | IMPLEMENTED (no migration) | IMPLEMENTED | IMPLEMENTED (reuses `/trusts/platform`, `/account/contacts`) | VERIFIED (`5` CLI unit tests) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`) | VERIFIED (disposable only; real owner not yet provisioned) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Session Revocation on Operator Deactivation / Role Revocation | N/A | IMPLEMENTED | N/A | N/A | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED (disposable) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Dedicated `/platform` Control Center | N/A | NOT STARTED (read APIs) | NOT STARTED (lives at `/trusts/platform`) | NOT TESTED | NOT TESTED | NOT TESTED | NOT IMPLEMENTED | N/A (not built) | **NOT STARTED** |
| Support Grants & Emergency Suspension | IMPLEMENTED | IMPLEMENTED | PARTIALLY IMPLEMENTED (customer grant UI only; no operator-side screen) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | PARTIALLY VERIFIED (grant/withdraw in UI; use checked API-layer) | VERIFIED FOR TESTED SCOPE | PENDING REVIEW | **PARTIALLY IMPLEMENTED** |

## D. Database Implementation
- **Tables (`backend/app/platform/models.py`):** `platform_operator` (unique `user_id`, `status IN ('ACTIVE', 'INACTIVE')`), `platform_role_assignment` (`PLATFORM_OWNER`, `PLATFORM_SUPPORT`, `PLATFORM_SECURITY`), `platform_bootstrap` (`id = 1` single-row guard), `support_access_grant`, `support_access_grant_action`, `emergency_suspension`, `suspension_review`, `recovery_case`, `notification_obligation`, `platform_audit_event`, `platform_security_event`.
- **No migration was needed** (head remains `0020`): activation uses the existing `password_credential` and `user_account.verified_email`; pending state is derived, not stored.

## E. Backend Implementation
- **CLI & Admin (`backend/app/platform/cli.py`, `admin.py`):** `bootstrap()`, `add_operator()`, `set_operator_status()` (revokes sessions on `INACTIVE`), `grant_operator_role()`, `revoke_operator_role()` (revokes sessions), **`activate_owner_credentials()`** (`@guarded("platform.owner.activate")`), `_revoke_operator_sessions()`, `_keep_an_owner()` (last-active-owner guard, unchanged). Requires `migrator` DB credentials and `validate_migration_target()`.
- **Platform Service (`backend/app/platform/service.py`):** `require_platform_role()` (refuses `PLATFORM_ACTIVATION_PENDING`), `require_platform_owner()`, `appoint_first_administrator()`, **`operator_identity_pending()`**. `authz/access.py::_support_access` also returns no authority while pending.
- **Activation gate — **Accepted rule (Product Owner, FOUNDATION-CLOSURE-002 acceptance, 10 December 2026):** every platform operator needs a verified email on the account, **whatever the sign-in method** (password, mobile OTP, external identity provider, or none). An identity provider's `email_verified` claim is **not** accepted: no identity-provider contract for trusting it has been approved, so the rule fails closed (the claim is never read for authority and never written to the account). A future approved contract must set the verification through its own explicit, audited path. Implemented in `operator_identity_pending()` (pending ⇔ `user_account.verified_email IS NULL`; a missing account counts as pending). Regression tests: `test_foundation_closure_002.py` (IdP-only operator with a verified claim, an unverified claim and no claim is refused over HTTP; gains authority only after platform verification; service-layer fail-closed for bare, mobile-verified and IdP-bound operators).
- **Auth Integration (`backend/app/api/auth.py`):** `get_current_user` (`/auth/me`) resolves active `PlatformOperator` + active `PlatformRoleAssignment`s into `is_platform_operator` and `platform_roles`.
- **Org Endpoints (`backend/app/api/organizations.py`):** `POST /organizations`, `POST /organizations/standalone-school`, `POST /organizations/{id}/{activate,deactivate}`, `POST /organizations/{id}/super-admins/invitations` all require `PlatformContext` + `require_platform_owner`.

## F. Frontend Implementation
- **Current Route:** `web/src/app/trusts/platform/page.tsx` → `web/src/components/trusts/platform.tsx` (`PlatformAdmin`), gated by `RequirePlatformOwner` (`web/src/components/trusts/require.tsx`).
- **Navigation (`web/src/components/app-shell.tsx`):** `MainNav` hides `/trusts` when `isPlatformOperator` is true and shows `/trusts/new`, `/trusts/onboard-school`, `/trusts/platform` when `isPlatformOwner` is true.
- **Brand context (`BRAND-001`):** an activated platform operator sees "Platform Administration" under VEENAKSHARA in the application bar, never a customer name outside their own memberships; a pending operator sees no context.
- **Post-Login Redirect:** `homeFor(me)` (`web/src/lib/api/auth.ts`): operator → `/trusts/platform`; pending operator → `/account/contacts`; others → `/trusts`; an explicit safe `next` wins. `RequirePlatformOwner` and `TrustList` show the `PlatformActivationPending` notice while pending.

## G. Security and Authorization
- **Confirmed:** Active operator/role/account checks in `require_platform_role`; `_keep_an_owner` prevents 0 active owners; `AuthSession` issuance and `appoint_first_administrator` block operator/tenant crossover; `SupportAccessGrant` capped at 7 days (`MAX_SUPPORT_DAYS = 7`).
- **Closed (`OWNER-ACTIVATION-001`):** operator deactivation and role revocation now revoke sessions in the same transaction. Owner activation requires an explicit active `PLATFORM_OWNER` role and a verified email; no email is auto-verified; no password exists in code, argv, env templates or reports; no authority is inferred from an email domain; there is no public owner-registration route.

## H. Verification Evidence
- **`FOUNDATION-CLOSURE-002` (2026-12-10, Claude, disposable only):** integration tests (`test_foundation_closure_002.py`): pending → `403 PLATFORM_ACTIVATION_PENDING` → verify email → roles → create organization `201` → no tenant school data → email sign-in; activation refusals leave nothing behind; deactivation and role revocation revoke sessions; last-owner guard repeated; ordinary users refused platform actions. E2E harness negative CLI checks on every run (second bootstrap refused, activation with no stdin refused, weak password refused, repeat activation refused, `email_verified_at` still `NULL`). Browser: owner signs in → pending notice → verifies email via captured code → `/trusts/platform` → registers Trusts, appoints first Super Administrators, onboards a standalone school, deactivates and reactivates a Trust.
- **`FOUNDATION-CLOSURE-002-ACCEPT` (2026-12-10, Claude):** full disposable backend suite **`1,242` passed / `0` failed / `0` skipped** (`school-erp-verify-da71a059`), drills verified; accepted by the Product Owner.
- **`BRAND-001` (2026-12-10, Claude, run `b580895d`):** owner activation and platform specs re-ran on the rebranded UI (`18/18`); the "Platform Administration" context was verified in the browser.
- **`AUTH-JOURNEY-002` (2026-12-10, Antigravity):** `python -m app.platform.cli bootstrap --email owner@e2e.example.test` succeeded in disposable DB (`OK: operator user id 1, status ACTIVE`); non-operator `POST /api/v1/organizations` denied with `403 ACCESS_DENIED`. HTTP login as `PlatformOperator` marked **BLOCKED**.
- **`PLATFORM-OWNER-001` (2026-12-10, Antigravity):** Static architecture & readiness audit completed; proposals documented below.

## I. Outstanding Gaps and Limitations
- **Real Product Owner account not provisioned** (out of scope; disposable databases only). Procedure: §J.
- **Deferred by the revised priority:** `/platform` Control Center and `/api/v1/platform/*` read APIs; operator-side support-grant screen.
- **Support grants over HTTP:** only `GET /organizations/{id}` currently accepts `X-Support-Grant-Id`; other granted actions (e.g. listing schools) are not yet routed through the grant.
- **DEFERRED (Product Owner, 10 December 2026) to the Platform Administration milestone:** expanded support-access HTTP coverage and the operator-side support UI.
- **No approved identity-provider contract** for a provider-asserted verified email; IdP-only operators must verify the email in the app until one is approved.

### Future Platform Administration scope (approved direction; not implemented)
- Dedicated Platform Control Center (`/platform`) and `/api/v1/platform/*` read APIs.
- Operator administration in the UI (today CLI only).
- Customer and institutional oversight (organization directory, audit and security feeds).
- Expanded authorized support workflows (grant enforcement beyond `GET /organizations/{id}`, operator-side screen).
- Module catalogue administration, commercial package configuration, customer subscriptions, Trust-wide and school-specific entitlements.
- Entitlement enforcement independent of user permissions and tenant/school authorization (`CAT-005`), with subscription audit and lifecycle management.
- **Deferred decisions:** pricing, package definitions, grace periods and billing ([PRODUCT-SCOPE.md](../PRODUCT-SCOPE.md), `CAT-003`–`006`).

## J. Dependencies and Next Work
- **Real owner provisioning procedure (no secrets; to run only when the Product Owner authorizes it, against the target persistent database, after a verified backup):**
  1. Confirm the target is the intended persistent database and that the migration/approval guards pass (`SCHOOL_ERP_ENV`, migrator credentials from the external env files — never typed on a command line).
  2. `uv run python -m app.platform.cli bootstrap --email <owner's real email>` — creates the operator and `PLATFORM_OWNER` role; refused if the platform was bootstrapped before.
  3. `uv run python -m app.platform.cli activate-owner --user-id <id printed in step 2> --username <chosen username>` — type the password twice at the hidden prompt. Do not use `--password-stdin` interactively, do not put the password in a script, history, env file or ticket.
  4. Sign in at `/login` with the username and password. The app shows "Verify your email to activate platform access".
  5. On `/account/contacts`, add the same email, enter the 6-digit code (requires an approved real email provider in that environment — capture delivery is refused outside development/test), and confirm `/trusts/platform` opens.
  6. Record the operator id and date (not the password) in the operational log; keep the last-owner guard in mind before adding or removing owners.
- Next: School Foundation (approved sequencing), then the `/platform` Control Center.

## K. Relevant Milestone History
See [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) (`TRUST-001`–`014`, `AUTH-JOURNEY-002`, `PLATFORM-OWNER-001`, `OWNER-ACTIVATION-001`, `FOUNDATION-CLOSURE-002`).

## L. Maintenance Metadata
- **Last Updated:** 2026-12-10 | **Last Activity:** `GIT-CHECKPOINT-002` reconciliation (accepted `OWNER-ACTIVATION-001`, `FOUNDATION-CLOSURE-002-ACCEPT`) | **Baseline:** `GIT-CHECKPOINT-002` commit on `main` (parent `1cb8fcc`) | **Workstream:** Platform Administration
