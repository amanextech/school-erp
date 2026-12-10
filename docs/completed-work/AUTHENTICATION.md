# Authentication — Implementation Record

## A. Module Overview
- **Purpose:** Shared identity, registration, sign-in, server-side sessions, CSRF protection, rate limiting, password recovery, verified contact linking, and fresh reauthentication (`AUTH-001`–`021`, `AUTH-SEC-002`–`004`).
- **Approved Target Sign-In Methods:** (1) Username + password, (2) Verified email + password, (3) Verified mobile + password, plus retained Email OTP and Mobile OTP. Standalone authenticator-app TOTP/MFA was **removed** (`AUTH-SEC-004`, migration `0017`).

## B. Current Implementation Summary
- **Implemented:** Username registration; **unified password sign-in by username, verified email or verified mobile** (`POST /auth/login/password`, `AUTH-CLOSURE-001`); Argon2id; server-side `AuthSession` with sliding idle/absolute expiry; pre-auth & session-bound HMAC CSRF; rate limiters (including per-account limiting across all of an account's identifiers); verified contact linking; fresh reauthentication; password change; Email/Mobile OTP sign-in and registration; password recovery.
- **Non-production delivery (`AUTH-CLOSURE-002`):** capture-only `EmailDeliveryAdapter` / `SmsDeliveryAdapter` (`backend/app/authn/delivery_capture.py`), **disabled by default**, allowed only in `development`/`test`, fail-closed elsewhere. With capture enabled, OTP and recovery were exercised end to end in a real browser. Without it (and in every non-dev environment until a real provider is approved), OTP/recovery still return `503 *_PROVIDER_NOT_CONFIGURED`.
- **Not Implemented / Not Approved:** A real email/SMS provider (procurement and approval pending); durable delivery queue.

## C. Capability-Level Status Matrix

| Capability | Database | Backend | Frontend | Unit Tests | Integration Tests | Browser Acceptance | Runtime Readiness | Owner Acceptance | Overall Status |
|---|---|---|---|---|---|---|---|---|---|
| Username Registration & Password Login | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`) | VERIFIED FOR TESTED SCOPE | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Verified Email + Password Login | IMPLEMENTED (reused, no migration) | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`) | VERIFIED (dev, disposable) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Verified Mobile + Password Login | IMPLEMENTED (reused, no migration) | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`) | VERIFIED (dev, disposable) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Session Lifecycle, Logout & Reauth | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`) | VERIFIED FOR TESTED SCOPE | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Pre-Auth & Session CSRF | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (`FOUNDATION-CLOSURE-002`, CSRF via API-layer) | VERIFIED FOR TESTED SCOPE | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| Email / Mobile OTP & Recovery | IMPLEMENTED | IMPLEMENTED | IMPLEMENTED | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (capture adapter) | VERIFIED FOR TESTED SCOPE (capture adapter) | DEV/TEST ONLY (no real provider) | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED (provider pending)** |
| Capture-Only Delivery Adapters (non-production) | N/A | IMPLEMENTED | N/A | VERIFIED (`15` unit tests) | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | DEV/TEST ONLY, fail-closed elsewhere | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| External IdP (`/login`, `/callback`) | IMPLEMENTED | IMPLEMENTED | N/A | VERIFIED FOR TESTED SCOPE | BLOCKED (`503 IDP_NOT_CONFIGURED`) | N/A | BLOCKED | PENDING REVIEW | **PARTIALLY IMPLEMENTED** |
| Standalone TOTP/MFA | SUPERSEDED | SUPERSEDED | SUPERSEDED | N/A | N/A | N/A | N/A | ACCEPTED (`AUTH-SEC-004`) | **SUPERSEDED** |

## D. Database Implementation
- **Models & Tables:** `UserAccount` (`user_account` in `backend/app/authz/models.py`) with `username` (unique, 3–32 lowercase), `login_email`, `email_verified_at`, persisted computed `verified_email` (unique), `mobile_number`, `mobile_verified_at`, persisted computed `verified_mobile` (unique), `account_status`.
- **Authn Models (`backend/app/authn/models.py`):** `AuthSession` (`auth_session`), `PasswordCredential` (`password_credential`), `ExternalIdentity` (`external_identity`), `UserInvitation` (`user_invitation`), `MobileRegistrationIntent`, `MobileOtpChallenge`, `EmailRegistrationIntent`, `EmailOtpChallenge`, `PasswordRecoveryToken`, `ContactLinkChallenge`.
- **Migrations:** `0006`, `0008`–`0017`, `0020`. Email/password and mobile/password login were added **without a migration** (head remains `0020`): the lookup uses the existing persisted computed columns `verified_email` / `verified_mobile`, which are `NULL` until verified, so an unverified contact can never sign in.

## E. Backend Implementation
- **API (`backend/app/api/auth.py`):** `/auth/login/csrf`, **`/auth/login/password`** (new; shared `_password_login` helper), `/auth/login/username` (kept for compatibility, delegates to the same helper), `/auth/session`, `/auth/csrf`, `/auth/me`, `/auth/logout`, `/auth/username-availability`, `/auth/register/{username,email,mobile}`, `/auth/login/{email,mobile}/{otp,verify}`, `/auth/password/{forgot,reset,change}`, `/auth/contacts/*`, `/auth/reauthenticate*`, `/auth/sessions*`.
- **Services:** `backend/app/authn/accounts.py` (`authenticate_password(identifier_type, identifier, password)` — `authenticate_username_password` is now a thin wrapper; `normalize_password_identifier`, `password_login_limiter_keys`, `password_login_account_keys`; `register_username_password_account`, `request_password_recovery`, etc.), `backend/app/authn/service.py` (`issue_session_for_*`, `lookup_valid_session`, `revoke_session`, `revoke_all_user_sessions`), `backend/app/authn/passwords.py` (Argon2id 64 MiB/3 iter/2 lanes, 12–128 chars), `backend/app/authn/csrf.py`, `backend/app/authn/abuse.py` (`SharedRateLimiter`, fail-closed in prod), `backend/app/authn/config.py`.
- **Delivery capture (`backend/app/authn/delivery_capture.py`, `backend/app/main.py`):** `build_capture_adapters_from_env()` reads `SCHOOL_ERP_DELIVERY_CAPTURE` (`memory` | `file`; unset = off), refuses any `SCHOOL_ERP_ENV` other than `development`/`test`, and in `file` mode requires a run-scoped absolute directory and run id. Messages carry provider name `DEV_CAPTURE_NOT_DELIVERED`; `CapturedMessage.__repr__` redacts the secret; nothing is logged except a secret-free startup warning. No HTTP route exposes captured messages.
- **Dependencies (`backend/app/api/dependencies.py`):** `require_session_token`, `require_authenticated_session`, `require_csrf`, `cookie_secure_enabled()`.

## F. Frontend Implementation
- **Routes:** `web/src/app/(public)/{login,register,forgot-password,reset-password}/page.tsx`, `web/src/app/account/{page,contacts,security,sessions}/page.tsx`, `web/src/app/invitations/accept/page.tsx`.
- **Components & Client:** `web/src/components/auth/{login,register,recovery,ui}.tsx`, `web/src/lib/identifier.ts` (format-only classification + `asUsername` ambiguity toggle), `web/src/lib/api/client.ts` (in-memory CSRF + `SESSION_CHANGED` guard), `web/src/lib/session.tsx` (`SessionProvider`, `useAccess`).
- **Password-first sign-in (`AUTH-CLOSURE-001`):** `UnifiedLogin` asks for the identifier, then a password for every kind; for an email or mobile it also offers "Email me a sign-in code instead" / "Text me a sign-in code instead". An all-digit entry defaults to a mobile number with an explicit "Use it as a username" choice. After sign-in an explicit safe `next` wins; otherwise `homeFor(me)` sends a platform operator to `/trusts/platform`, a pending (unverified-email) operator to `/account/contacts`, and everyone else to `/trusts`.

## G. Security and Authorization
- **Platform operators (`FOUNDATION-CLOSURE-002-ACCEPT`, approved 10 December 2026):** every platform operator must verify an email in the app before holding platform authority, whatever the sign-in method; there is no external identity-provider exemption, and provider `email_verified` claims fail closed until an identity-provider contract is approved. Details: [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md).
- **No second factor:** authenticator-app TOTP/MFA remains removed (`AUTH-SEC-004`); sensitive changes use fresh reauthentication.
- **User Enumeration:** `authenticate_password` runs a dummy Argon2id verification on missing/invalid users and returns uniform `401 INVALID_CREDENTIALS` for every identifier type (unknown, unverified contact, wrong password, inactive, suspended, no credential); `request_password_recovery` returns generic `202`.
- **Rate limiting across identifiers (decision recorded, `FOUNDATION-CLOSURE-002`):** a failed password attempt is charged to the (client, typed identifier) bucket **and** to every identifier of the matched account, so switching between username, email and mobile does not multiply the attempt budget. Accepted trade-off: an attacker who already knows two identifiers of one account could infer they belong together from a shared lockout; this reveals no credential and is weaker than the per-target lockout already in place.
- **Cookies:** `HttpOnly=True`, `SameSite=lax`, `Cache-Control: no-store`; `Secure` defaults to `True` unless `SCHOOL_ERP_COOKIE_SECURE=false`.
- **Session Bounds:** `SessionPolicy` (`8h` absolute, `30m` idle, `1m` touch throttle); prior session revoked on re-login.
- **Dev Warning:** When `SCHOOL_ERP_ENV` is unset, FastAPI uses ephemeral per-process CSRF/OTP secrets and an in-memory rate limiter.

## H. Verification Evidence
- **`FOUNDATION-CLOSURE-002` (2026-12-10, Claude, disposable stacks only):**
  - Backend: `backend/tests/test_foundation_closure_002.py` (`14` integration tests, disposable MariaDB) + `test_delivery_capture_unit.py` (`15`) + `test_platform_cli_unit.py` (`5`). Full disposable suite results are in `MILESTONE-REGISTER.md`.
  - Browser (Playwright `1.65.2` driving installed Microsoft Edge, `infrastructure/e2e-environment.ps1`): registration by username / email+code / mobile+code; sign-in by username, verified email and verified mobile with password; email and mobile code sign-in; uniform refusals; all-digit username choice; profile, contact verification, password change, session list and remote revocation, sign-out and protected screens afterwards; recovery link (invalid, valid once, replay refused, other sessions ended, old password refused). CSRF/redirect/privileged-route checks were run from inside the page with `fetch()` and are reported as **API-layer**, not browser, checks. Mobile viewport (Pixel 7 emulation): registration, sign-in, account screens without horizontal overflow.
- **`FOUNDATION-CLOSURE-002-ACCEPT` (2026-12-10, Claude):** full disposable backend suite **`1,242` passed / `0` failed / `0` skipped** (`school-erp-verify-da71a059`), including IdP-only operator regression tests.
- **`BRAND-001` (2026-12-10, Claude):** the 8 desktop auth browser specs and the mobile spec re-ran unchanged on the rebranded UI — run `school-erp-verify-e2e-b580895d`, **`18/18`** overall. Backend not re-run (no backend change).
- **`AUTH-JOURNEY-002` (2026-12-10, Antigravity, `main` @ `1cb8fcc`, disposable `0020` stack via Next.js proxy `3001` → FastAPI `8001`):**
  - **Result:** **PARTIAL** — **`32/32` executed tests PASSED**, `0` failed.
  - Verified: `/`, `/login`, `/register`, `/trusts`, `/forgot-password`, `/reset-password` (`200`); username availability; login CSRF enforcement (`403`); field/password policy (`422`); registration (`201`, no session cookie); duplicate (`409`); uniform `401 INVALID_CREDENTIALS`; `HttpOnly`/`SameSite=lax` cookie; `/auth/me` & `/auth/session`; session CSRF missing/invalid/cross-session (`403`); logout + post-logout replay (`401`); anonymous/unassigned denial (`401`/`403`); fail-closed `503` on OTP & recovery.
  - **Limitations:** Browser DOM interactions were not executed (Playwright not installed); OTP/recovery and operator HTTP login were blocked.
- **Historical (`FOUNDATION-UI-REGRESSION-001` / `FOUNDATION-RCA-002`, agent-reported):** `283/283` Vitest and `1,203`/`1,204` backend tests in disposable runs; earlier browser journeys recorded in `FOUNDATION-FIX-002`.

## I. Outstanding Gaps and Limitations
- **DEFERRED — production email and SMS provider selection** (Product Owner, 10 December 2026): not selected or approved; production/staging OTP and recovery remain `503` by design until then.
- **External identity providers:** no provider is configured and no IdP contract for trusting a provider-asserted verified email is approved; such a claim confers nothing (platform operators must verify the email in the app).
- **Synthetic `.test` addresses:** `email_validator` rejects the reserved `.test` TLD, so contact verification and sign-in refuse `@….test` emails (bootstrap's email check accepts them). Synthetic data uses `@synthetic.example`. A product decision is needed only if `.test` addresses must be supported.
- **Shared-IP limits in test runs:** registration and code-issue limiters count per client IP (e.g. 5 email registrations / 10 email codes per 5 minutes). Behind the local Next.js proxy every browser request shares one IP, so repeated acceptance runs against one stack hit the limits — working as designed; each acceptance run uses a fresh stack.
- **Delivery durability:** login-OTP and recovery messages are still sent in-process after the response (see API reference §11).

## J. Dependencies and Next Work
- Select and approve a production email/SMS provider (separately gated); then add a provider adapter behind the same interface. No further sign-in method work is pending for the foundation.

## K. Relevant Milestone History
See [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) (`AUTH-001`–`021`, `AUTH-SEC-003`, `AUTH-SEC-004`, `AUTH-JOURNEY-001`, `AUTH-JOURNEY-002`, `PLATFORM-OWNER-001`, `AUTH-CLOSURE-001`–`003`, `FOUNDATION-CLOSURE-002`).

## L. Maintenance Metadata
- **Last Updated:** 2026-12-10 | **Last Activity:** `GIT-CHECKPOINT-002` reconciliation (accepted `AUTH-CLOSURE-001`–`003`) | **Baseline:** `GIT-CHECKPOINT-002` commit on `main` (parent `1cb8fcc`) | **Workstream:** Authentication
