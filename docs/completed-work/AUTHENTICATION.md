# Authentication — Implementation Record

## A. Module Overview
- **Purpose:** Shared identity, registration, sign-in, server-side sessions, CSRF protection, rate limiting, password recovery, verified contact linking, and fresh reauthentication (`AUTH-001`–`021`, `AUTH-SEC-002`–`004`).
- **Approved Target Sign-In Methods:** (1) Username + password, (2) Verified email + password, (3) Verified mobile + password, plus retained Email OTP and Mobile OTP. Standalone authenticator-app TOTP/MFA was **removed** (`AUTH-SEC-004`, migration `0017`).

## B. Current Implementation Summary
- **Implemented:** Username registration; **unified password sign-in by username, verified email or verified mobile** (`POST /auth/login/password`, `AUTH-CLOSURE-001`); Argon2id; server-side `AuthSession` with sliding idle/absolute expiry; pre-auth & session-bound HMAC CSRF; rate limiters (including per-account limiting across all of an account's identifiers); verified contact linking; fresh reauthentication; password change; Email/Mobile OTP sign-in and registration; password recovery.
- **Non-production delivery (`AUTH-CLOSURE-002`):** capture-only `EmailDeliveryAdapter` / `SmsDeliveryAdapter` (`backend/app/authn/delivery_capture.py`), **disabled by default**, allowed only in `development`/`test`, fail-closed elsewhere. With capture enabled, OTP and recovery were exercised end to end in a real browser. Without it (and in every non-dev environment until a real provider is approved), OTP/recovery still return `503 *_PROVIDER_NOT_CONFIGURED`.
- **Legal notices and navigation (`PRIVACY-LEGAL-001-BE`, `PRIVACY-001-FE-03-FE-04`, `FOUNDATION-REGRESSION-REMEDIATION-001`):** all three registration paths integrate `GET /legal/registration-requirements` (`web/src/components/auth/register.tsx`) with separate unticked acknowledgements, `enforced` vs `optional` handling, and `LegalStatusBanner` for signed-in confirmations. `DEF-P1-002` restored context-specific legal navigation (`LegalPageLayout`, `PublicLegalPage`, `LegalShell`, `PlatformShell` `from="platform"`, `?context=register`), rendering the orange/black `variant: "primary"` Back CTA for Platform/authenticated contexts while keeping registration collection notices free of a Back CTA, validating return destinations against safe internal routes, and reusing the existing legal tab when switching documents.
- **Authenticated empty-dashboard shell (`DEF-P1-001`, `FOUNDATION-REGRESSION-REMEDIATION-001`):** `InstitutionalWorkspace` (`web/src/components/dashboard/institutional-workspace.tsx`) wraps users with zero institutional memberships and platform operators in `WorkspaceShell` (consistent branding/header, My Account link, visible `Sign out`, `PlatformFooter`, and appropriate empty-membership state without exposing unauthorized institutional navigation).
- **Personal profile name management (`OBS-P1-001`, `REM-NEW-001`, `FOUNDATION-REGRESSION-REMEDIATION-001`):** `ProfileNameCard` (`web/src/components/account/profile-name.tsx`, mounted in `/account/page.tsx`) provides editable personal name controls using `PATCH /api/v1/auth/me/profile` while preserving existing identity-verification safeguards, no contact-verification bypass, and no institutional-authority modification. Removed redundant `useSession().retry()` (`REM-NEW-001`) so save confirmation banners persist and survive page reload.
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

### Own profile name (`GROUP-C-PLATFORM-OPERATIONS-001`, 11 December 2026)
- **Root cause of missing operator names:** platform operators were created with only a login email (`admin._new_operator`), and activation set only the username and credential, so `first_name` / `last_name` stayed `NULL` and the shell fell back to a neutral label.
- **Mechanism:** `PATCH /auth/me/profile` (session + CSRF, authority identity; `app/authn/profile.py`, `update_own_name`) changes only the caller's first and last name, validated (`person_name`) and audited (`user_account.profile_name_updated`). Operator provisioning now accepts names; `set-operator-name` corrects an existing operator from the CLI. See [FOUNDATION-API-REFERENCE.md](../FOUNDATION-API-REFERENCE.md) Part IV.
- **Development data:** `dev.platform.owner` (user 1) set to Amit Kadia through `set-operator-name` after a verified backup; only that account changed (audit event 76).

### Session activity touch (`PRE-COMMIT-HEALTH-001` / REL-001, 11 December 2026)
- `lookup_valid_session` validates in a read-only transaction; `_touch_session` then records `last_activity_at` (at most once per `touch_interval`) in a separate transaction guarded by `status = ACTIVE` and `last_activity_at < now`. A concurrent conflict (`ConcurrentUpdate`) skips the touch without retry. Concurrent reads of one session no longer return 409. Evidence: [FOUNDATION-RISKS-AND-INCIDENTS.md](../FOUNDATION-RISKS-AND-INCIDENTS.md) REL-001.

## F. Frontend Implementation
- **Routes:** sign-in entry points `web/src/app/page.tsx` (`/`, institutional) and `web/src/app/platform/page.tsx` (`/platform`, Platform Administration) — see "Two sign-in entry points" below; `web/src/app/(public)/{register,forgot-password,reset-password}/page.tsx`, `web/src/app/account/{page,contacts,security,sessions}/page.tsx`, `web/src/app/invitations/accept/page.tsx`.
- **Components & Client:** `web/src/components/auth/{login,register,recovery,ui}.tsx`, `web/src/lib/identifier.ts` (format-only classification + `asUsername` ambiguity toggle), `web/src/lib/api/client.ts` (in-memory CSRF + `SESSION_CHANGED` guard), `web/src/lib/session.tsx` (`SessionProvider`, `useAccess`).
- **Password-first sign-in (`AUTH-CLOSURE-001`):** `UnifiedLogin` asks for the identifier, then a password for every kind; for an email or mobile it also offers "Email me a sign-in code instead" / "Text me a sign-in code instead". An all-digit entry defaults to a mobile number with an explicit "Use it as a username" choice. After sign-in an explicit safe `next` wins; otherwise `homeFor(me)` sends a platform operator to `/trusts/platform`, a pending (unverified-email) operator to `/account/contacts`, and everyone else to `/trusts`. *(Superseded: `DASHBOARD-001-UI` sends activated operators to `/platform` and everyone else to `/dashboard`.)*
- **Two sign-in entry points (`AUTH-ROUTING-001-R2`, 2026-12-11, Product Owner decision):** exactly two public locations render the one shared `Login` component (`components/auth/login.tsx`, prop `context`): `/` ("Institutional Sign In") and `/platform` ("Platform Administration Sign In"). Same API calls, session cookie, CSRF, Turnstile and OTP/recovery flows; no second authentication implementation. `/login` is retired: its page was removed and `next.config.ts` answers `307 → /` (query, e.g. `next`, preserved). Entry rules (`web/src/lib/entry.ts`): after the server accepts the credentials, `mayUseEntry` allows platform operators only at `/platform` and non-operators only at `/`; an account at the wrong entry is signed straight out again (`POST /auth/logout`) and shown a link to its own entry, so no account category is revealed before credentials are validated and no session is left. Signed-in visits: an institutional user at `/` continues to a safe `next` or `/dashboard`; an operator at `/` gets only a link to `/platform`; a non-operator at `/platform` sees an access-denied notice. Signed-out visits to protected routes redirect to `signInHref(path)`: `/platform`, `/trusts/platform`, `/trusts/new`, `/trusts/onboard-school` → `/platform?next=…`; everything else → `/?next=…`. Sign-out returns operators to `/platform?signed_out=1` and everyone else to `/?signed_out=1`; "sign out here" on the sessions page goes to the same entry. Registration, recovery and invitation links point to `/`. An unsafe `next` is ignored (the account's home is used). The sign-in/access gate now lives in the `/platform` and `/dashboard` pages, not their layouts (see the Next.js instant-navigation note in [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md) and `web/src/design-system/README.md`). Known limitation: a signed-out platform operator opening a shared route such as `/account` is sent to `/`; the refusal there links to `/platform?next=…`.

- **Single-step sign-in (`GROUP-A-UI-FIX-001`, 2026-12-11, Product Owner decision; supersedes the two-step identifier → Continue → password flow):** at both `/` and `/platform` the identifier, password (Show/Hide, `autocomplete="current-password"`), "Forgot your password?", the Turnstile widget (after the fields, before the button) and **Sign in** are shown at once; there is no Continue step. The identifier is classified and validated on submit; for a verified email or mobile "Email / Text me a sign-in code instead" stays available as the alternative. No Remember Me. CSRF, rate limits, session handling and the API calls are unchanged. "New here? Create an account" is shown on the institutional entry `/` only; the Platform Administration entry `/platform` has no registration link.
- **Sign-out confirmation (`GROUP-B-LEGAL-AND-UX-001`, 2026-12-11):** sign-out still revokes the session first, then opens the entry with `?signed_out=1`. The sign-in form reads the marker once into component state and removes it at once with `history.replaceState` (other parameters such as `next` kept), so "You have signed out." shows once and never on refresh, Back or a later visit; no browser storage is used. Root cause of the earlier behaviour: the marker stayed in the address. A router navigation was not used to remove it because it re-rendered `/platform` and lost the confirmation (found in the browser). The sign-in helper "You will enter your password next." is gone; verified email and mobile keep a one-time-code hint, username has none.
- **Local Turnstile (`GROUP-A-UI-FIX-001`, Product Owner authorization for local development only):** Cloudflare's published always-pass **test** keys are configured in git-ignored local files only (`%LOCALAPPDATA%\SchoolERP\app.env`: `SCHOOL_ERP_TURNSTILE_MODE=enforce` + test secret; `web/.env.local`: test site key). No repository, staging or production configuration changed; `TurnstileConfig.from_env` still refuses a test secret in `staging` and `production` (re-checked). With the always-pass secret any well-formed token passes, so locally only a missing or malformed token can be shown to fail.

## G. Security and Authorization
- **Platform operators (`FOUNDATION-CLOSURE-002-ACCEPT`, approved 10 December 2026):** every platform operator must verify an email in the app before holding platform authority, whatever the sign-in method; there is no external identity-provider exemption, and provider `email_verified` claims fail closed until an identity-provider contract is approved. Details: [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md).
- **No second factor:** authenticator-app TOTP/MFA remains removed (`AUTH-SEC-004`); sensitive changes use fresh reauthentication.
- **User Enumeration:** `authenticate_password` runs a dummy Argon2id verification on missing/invalid users and returns uniform `401 INVALID_CREDENTIALS` for every identifier type (unknown, unverified contact, wrong password, inactive, suspended, no credential); `request_password_recovery` returns generic `202`.
- **Rate limiting across identifiers (decision recorded, `FOUNDATION-CLOSURE-002`):** a failed password attempt is charged to the (client, typed identifier) bucket **and** to every identifier of the matched account, so switching between username, email and mobile does not multiply the attempt budget. Accepted trade-off: an attacker who already knows two identifiers of one account could infer they belong together from a shared lockout; this reveals no credential and is weaker than the per-target lockout already in place.
- **Cookies:** `HttpOnly=True`, `SameSite=lax`, `Cache-Control: no-store`; `Secure` defaults to `True` unless `SCHOOL_ERP_COOKIE_SECURE=false`.
- **Session Bounds:** `SessionPolicy` (`8h` absolute, `30m` idle, `1m` touch throttle); prior session revoked on re-login. Under `AUTHORITY-ALIGNMENT-001` + `R1` (`0026` candidate), `WorkspaceContext` tokens are bound to `auth_session` (max `32` active contexts per session), revoked on logout, `revoke_session`, and `revoke_all_user_sessions`, and expired rows are purged by `expire_authentication_artifacts`.
- **Bot check (`SECURITY-FOUNDATION-001`, 11 December 2026, acceptance pending):** Cloudflare Turnstile protects password sign-in, sign-in and registration code sending, username registration and password-recovery requests. Header `X-Turnstile-Token`; the API verifies each token with Siteverify (hostname, action, single use, 5 s timeout) after pre-auth CSRF and before rate limits and business logic; it fails closed (`403 BOT_CHECK_REQUIRED` / `BOT_CHECK_FAILED`, `503 BOT_CHECK_UNAVAILABLE`, `429` after 10 refused tokens). Off by default in development/test; staging/production refuse to start without `enforce`, a non-test secret and expected hostnames. The frontend `BotCheck` component (`web/src/components/auth/bot-check.tsx`) is rendered only on those steps; signed-in users are never challenged. Existing CSRF, rate limits, OTP and session controls are unchanged. Details: [APPLICATION-SECURITY.md](../APPLICATION-SECURITY.md).
- **Security headers (`SECURITY-FOUNDATION-001`):** CSP, framing denial, nosniff, referrer and permissions policies on API and pages; HSTS only in staging/production (API) or `SCHOOL_ERP_HTTPS_ONLY=true` (web build).
- **Dev Warning:** When `SCHOOL_ERP_ENV` is unset, FastAPI uses ephemeral per-process CSRF/OTP secrets and an in-memory rate limiter.

## H. Verification Evidence
- **`FOUNDATION-CLOSURE-002` (2026-12-10, Claude, disposable stacks only):**
  - Backend: `backend/tests/test_foundation_closure_002.py` (`14` integration tests, disposable MariaDB) + `test_delivery_capture_unit.py` (`15`) + `test_platform_cli_unit.py` (`5`). Full disposable suite results are in `MILESTONE-REGISTER.md`.
  - Browser (Playwright `1.65.2` driving installed Microsoft Edge, `infrastructure/e2e-environment.ps1`): registration by username / email+code / mobile+code; sign-in by username, verified email and verified mobile with password; email and mobile code sign-in; uniform refusals; all-digit username choice; profile, contact verification, password change, session list and remote revocation, sign-out and protected screens afterwards; recovery link (invalid, valid once, replay refused, other sessions ended, old password refused). CSRF/redirect/privileged-route checks were run from inside the page with `fetch()` and are reported as **API-layer**, not browser, checks. Mobile viewport (Pixel 7 emulation): registration, sign-in, account screens without horizontal overflow.
- **`FOUNDATION-CLOSURE-002-ACCEPT` (2026-12-10, Claude):** full disposable backend suite **`1,242` passed / `0` failed / `0` skipped** (`school-erp-verify-da71a059`), including IdP-only operator regression tests.
- **`BRAND-001` (2026-12-10, Claude):** the 8 desktop auth browser specs and the mobile spec re-ran unchanged on the rebranded UI — run `school-erp-verify-e2e-b580895d`, **`18/18`** overall. Backend not re-run (no backend change).
- **`SECURITY-FOUNDATION-001` (2026-12-11, Claude, disposable only):**
  - Focused backend on the final source: **`844` passed / 0 / 0** (`school-erp-verify-613654cb`). Includes the Turnstile unit and integration tests, production-startup policy, the route structural guard, auth-flow and rate-limit tests, and isolation, support-grant, platform and privilege tests.
  - Browser with the real Turnstile widget (Cloudflare test keys) on every protected step: **`23/23`** (`school-erp-verify-e2e-81e2b023`).
  - Full backend before the last Turnstile change: **`1,333` passed** (`school-erp-verify-d34b3b00`). The full regression of the final source is deferred by the Product Owner.
  - Details: [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md).
- **`AUTH-JOURNEY-002` (2026-12-10, Antigravity, `main` @ `1cb8fcc`, disposable `0020` stack via Next.js proxy `3001` → FastAPI `8001`):**
- **`SIGNIN-VERIFY-0041` (2026-12-17, Claude Code, separate disposable runtime verification; no source, persistent-database or Git change; **not** the 54-activity assessment):** the three existing QA accounts (`dev.platform.owner`, `qa.trustee`, `qa.principal`; credentials read in memory from the DPAPI files described in [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md) §J, never displayed) signed in with the supported identifier-and-password method on a disposable stack built from the verified post-activation `0041` backup. **`15/15` checks passed:** `AC-01`/`02`/`03` Platform Owner opens `/platform` ("Platform Overview"), Trustee and Principal open `/dashboard` ("Trust Overview", "School Overview"); `AC-04` authorized pages and APIs answer `200` (owner: platform organizations, operators, metrics; trustee: own Trust, its schools and roles; principal: own School and its Trust's school list); `AC-05` refusals: owner `403` on tenant schools, roles and members; trustee `403` on the other Trust (`2`) and on platform APIs, `/platform` shows "restricted to platform operators", `/trusts/2` shows "You don't have access"; principal `403` on Trust roles, the other Trust and platform APIs, same UI refusals (the School workspace at `/trusts/1/roles` shows the School's own "School-applicable roles" view, not Trust roles); `AC-06` a browser refresh keeps the session and the page; `AC-07` sign-out shows the confirmation, protected pages return the sign-in form, back-navigation stays signed out and `/auth/me` and every protected API answer `401`. Isolated ports `3355`/`8012`/`3012`; passwords absent from reports and logs. Observation: a platform operator opening a Trust-workspace route sees the legal-document confirmation screen instead of a plain refusal. Evidence: `D:\School-ERP-Verification-Evidence\SIGNIN-VERIFY-0041\` (`journeys.log`, `report\results.json`, `18` screenshots showing only the synthetic QA addresses).
  - **Result:** **PARTIAL** — **`32/32` executed tests PASSED**, `0` failed.
  - Verified: `/`, `/login`, `/register`, `/trusts`, `/forgot-password`, `/reset-password` (`200`); username availability; login CSRF enforcement (`403`); field/password policy (`422`); registration (`201`, no session cookie); duplicate (`409`); uniform `401 INVALID_CREDENTIALS`; `HttpOnly`/`SameSite=lax` cookie; `/auth/me` & `/auth/session`; session CSRF missing/invalid/cross-session (`403`); logout + post-logout replay (`401`); anonymous/unassigned denial (`401`/`403`); fail-closed `503` on OTP & recovery.
  - **Limitations:** Browser DOM interactions were not executed (Playwright not installed); OTP/recovery and operator HTTP login were blocked.
- **Historical (`FOUNDATION-UI-REGRESSION-001` / `FOUNDATION-RCA-002`, agent-reported):** `283/283` Vitest and `1,203`/`1,204` backend tests in disposable runs; earlier browser journeys recorded in `FOUNDATION-FIX-002`.

- **`GROUP-A-UI-FIX-001` (2026-12-11, Claude, focused):** `tsc` 0; ESLint 0 on the changed files; Vitest `auth-journeys` + related **`114/114`**, `bot-check` **`9/9`**; disposable run `school-erp-verify-e2e-3eb9f5a2` (`infrastructure/e2e-environment.ps1 -Turnstile`, Playwright `--project=desktop platform-login`): **`3/3` passed**; report `%LOCALAPPDATA%\SchoolERP\reports\GROUP-A-UI-FIX-001` (results JSON + 3 screenshots; harness confirmed no test password in logs or report); environment removed — (1) both entries show identifier, password, Show password, Forgot link and a completed Turnstile check with no Continue; Create account absent on `/platform`, present on `/`; (2) server refuses login with no token (`403 BOT_CHECK_REQUIRED`) and a malformed token (`403 BOT_CHECK_FAILED`) before credential work, `/auth/me` stays 401; (3) owner sign-in at `/platform` sends `X-Turnstile-Token`, gets 200, `/auth/me` 200. Two earlier launches of the same run failed on invocation only (a project argument split wrongly; `-SkipBuild` refused with `-Turnstile`), not on the product. Dev server `:3000` (signed out): real Cloudflare test widget renders at both entries, also at 375 px (order password → widget → Sign in, no overflow). The user's running backend (`:8000`) has **not** been restarted, so Turnstile enforcement there is not yet active. Playwright scenarios with changed sign-in steps (`auth`, `security`, `trust`, `dashboard-workspaces`) were updated but **not run** (`GOV-001`).

- **`GROUP-B-LEGAL-AND-UX-001` (2026-12-11, Claude, focused):** Vitest `auth-journeys` and related **`119/119`** in total (new: confirmation once with the marker removed by `history.replaceState` and no router navigation; `next` kept; no notice on an ordinary visit; no password-next text). Production build against the synthetic mock API: institutional sign-out → `/` with the notice, reload without it; Platform sign-out → `/platform` with the notice, address cleaned, reload and fresh visit without it. Turnstile configuration untouched. Playwright `group-b` blocked (see [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md) §I).

## H1. `AUTH-BATCH-001` — `AUTH-022` to `AUTH-025` security controls (24 December 2026, developer-verified, not accepted)

Database and Backend only; migration `0052` is **not** activated on `school_erp_dev` (still `0051`). Code in this state must not run against `0051`.

- **`AUTH-022`:** verified contacts can be replaced (`replace: true`) or removed; either retires the old contact's codes and recovery tokens, revokes other sessions and workspace tokens, audits and queues security notices. Recovery accepts a chosen channel. Superseded codes and tokens are never sent.
- **`AUTH-023`:** reauthentication and password-change codes have their own purposes, bound to account and session (`0052`). Ending another session and operator recovery reset need proof at most 15 minutes old.
- **`AUTH-024`:** one session-cookie writer; `/callback` revokes a presented session; reset and revocation also end workspace tokens; a sign-in that races a password or contact change is refused.
- **`AUTH-025`:** endpoint inventory with a coverage test, 16 KiB JSON-only auth bodies, cross-site refusal, rate limit on invitation checks, registration no longer reveals existing contacts.
- **`AUTH-BATCH-001-R1` (approved corrections):** suspension ends sessions for good; step-up to lift a suspension and for recovery cases; SMS off in strict environments and never step-up or recovery proof over a stronger credential; contact conflicts reported only after proof of control. Administrator-assisted recovery is **not** implemented: the design is approved for `AUTH-034` (`DEC-AUTH-034-ASSISTED-RECOVERY`), and `AUTH-022` AC-07 stays outstanding until then. Report: `D:\\School-ERP\\Reports\\Authentication\\AUTH-BATCH-001-R1-REPORT.md`.
- Matrix and inventory: [AUTHENTICATION-API-SECURITY.md](../AUTHENTICATION-API-SECURITY.md). Evidence and open decisions: `D:\School-ERP\Reports\Authentication\AUTH-BATCH-001-IMPLEMENTATION-REPORT.md`.

## H2. `AUTH-BATCH-002` — `AUTH-026` to `AUTH-029` operations controls (24 December 2026, developer-verified, not accepted)

Database and Backend only; no migration. Not committed; `school_erp_dev` untouched.

- **`AUTH-026`:** strict startup also refuses a shared CSRF key, a per-process limiter from the production entry point and an unauthenticated Valkey.
- **`AUTH-027`:** an unreachable database answers `503 SERVICE_UNAVAILABLE`; failure matrix documented.
- **`AUTH-028`:** step-up and rate-limit refusals are recorded; `GET /platform/security-alerts`; `revoke-sessions` and `revoke-all-sessions` commands.
- **`AUTH-029`:** recorded maintenance runs, `GET /platform/authentication-maintenance`, optional periodic run, opt-in removal of abandoned registration details (two column grants).
- **`AUTH-BATCH-002-R1` (approved decisions):** alert thresholds adopted with suppression-safe counting; global events stay platform-level; emergency revocation audited; 30-day removal of abandoned registration details on by default (four tables' columns); wider secret and database-identity reuse checks.
- Detail, outstanding decisions and legal questions: [AUTHENTICATION-OPERATIONS.md](../AUTHENTICATION-OPERATIONS.md).

## H3. `AUTH-BATCH-003` — `AUTH-032` to `AUTH-036` communication, activation and recovery (24 December 2026, developer-verified, not accepted)

Database and Backend only. Candidate migration `0053`, not activated. Not committed. No real email or SMS sent; no provider configured.

- **`AUTH-032`:** Microsoft Graph adapter and templates behind the existing interface; durable secret-free outbox with bounded retry; operator alert email.
- **`AUTH-033`:** email activation by link or code; the invitee sets the password. Mobile-only onboarding is **not** built.
- **`AUTH-034`:** recovery by code; assisted recovery, disabled pending decisions.
- **`AUTH-035` / `AUTH-036`:** controls and qualification plan only. Live delivery and independent acceptance are **outstanding**; no SMS provider adapter exists.
- Carried findings: `M-1`, `M-2` (notices only; codes and links not durable), `L-1`, `L-2`, `L-3` addressed; `M-3` partly (no reassignment signal).
- Detail: [AUTHENTICATION-OPERATIONS.md](../AUTHENTICATION-OPERATIONS.md) sections 9 to 12 and `DEC-AUTH-BATCH-003-R1`.

## H4. `AUTH-BATCH-003-R1` — consolidated corrections (24 December 2026, developer-verified, not accepted)

- Batch 2 findings (H-1, M-1, L-1 to L-4) corrected; shared mail limits; mobile-only staff onboarding; recovery channel rule; assisted recovery permission, case views and audit.
- Migration `0053` remains a candidate; `school_erp_dev` stays at `0051`.
- Not live-qualified: Microsoft 365, SMS, inbox receipt. Frontend work outstanding.
- Evidence: `D:\School-ERP\Reports\Authentication\AUTH-BATCH-003-R1-CONSOLIDATED-REPORT.md`.

## H5. `AUTH-PASS-001` — consolidated Database and Backend completion (24 December 2026, developer-verified, not accepted)

- All actionable Database and Backend items from Batches 1 to 3 closed: mobile invitation disclosure, platform case cancellation, administrator invitation resend authority, SMS wording.
- No new migration; `0053` unchanged and still a candidate; `school_erp_dev` stays at `0051`.
- Outstanding items: Frontend (Pass 2), independent assessment and hardening (Pass 3), live providers. Register in the report.
- Evidence: `D:\School-ERP\Reports\Authentication\AUTH-PASS-001-CONSOLIDATED-REPORT.md`.

## H6. `AUTH-PASS-002` — consolidated Frontend and API integration (24 December 2026, developer-verified, not accepted)

- Frontend for `AUTH-022` to `AUTH-036`: activation, code recovery, mobile invitations, contact removal, step-up prompt and retry, cross-tab sign-out, assisted recovery (off by default), security alerts and maintenance views.
- One Backend change: the reset link now carries its token in the URL fragment.
- Outstanding: independent assessment (Pass 3), live providers. Not committed.
- Evidence: `D:\School-ERP\Reports\Authentication\AUTH-PASS-002-FRONTEND-REPORT.md`.

## H7. `AUTH-PASS-003` — final integration and hardening (24 December 2026, developer-verified, not accepted)

- Channel availability served to the screens (`GET /auth/capabilities`), failing closed.
- Assisted-recovery device credential moved from `localStorage` to an HttpOnly cookie; discard now cancels the case on the server.
- Operator invitation link corrected to the operator page and moved to the URL fragment.
- School-level recovery authorities have a side-navigation entry; release confirmation states that ended sessions are not restored.
- `bounded-run.ps1` removes owned resources with custom run prefixes.
- Evidence: `D:\School-ERP\Reports\Authentication\AUTH-PASS-003-FINAL-DEVELOPMENT-REPORT.md`.

## H8. `AUTH-FINAL-R1` — corrections from the independent assessment (24 December 2026, developer-verified)

`AUTH-INDEPENDENT-001` (Antigravity, commit `e8f660e`) returned **pass with acceptable or documented deferrals**: no Critical or High application defect; report at `D:\School-ERP\Assessment\reports\AUTH-INDEPENDENT-001-CONSOLIDATED-ASSESSMENT-REPORT.md`. Its mandatory corrections:

- **L-1:** the `0053` migration rehearsal now restores the head schema when it finishes.
- **pnpm** moved from `12.8.1` to `12.30.1` (`GHSA-jg5c-8mvg-5wph`); application dependencies unchanged.
- **Browser suite isolation:** `auth-pass-003.spec.ts` signs in only with accounts `assisted-recovery.spec.ts` never changes.

**Suite isolation for later runs:** `assisted-recovery.spec.ts` changes the passwords of `rec.staff` and `rec.lead`. A spec sharing its seeded stack must not sign in with an account another spec changes; give it its own seeded account, or run it on its own stack. `auth.spec.ts` runs on its own unseeded stack with assisted recovery off.

**Deferred recommendations (not mandatory):** a cancelled recovery case stays on the person's page until discarded or expired; a signed-out operator invitation link loses its token at sign-in; no confirmation after accepting a mobile invitation; school-only staff see "No Trusts to show"; "Member N" labels; staff table scrolls sideways at 768px; keyboard and screen-reader audit.

## H9. `MIG-AUTH-001` — `0052` and `0053` activated on `school_erp_dev` (25 December 2026)

Activated after a verified backup, a restore check and a rehearsal on the restored copy. `school_erp_dev` is at `0053`; earlier sections saying it stays at `0051` describe their own date. 11 grant statements (39 privileges, `school_erp_authority` only, no `DELETE`) were added from `grant-definitions.ps1`. The only data change is the `account_recovery.manage` permission, held by the two protected system roles. Live email, SMS and assisted recovery remain unconfigured. Evidence: `D:\School-ERP\Reports\Authentication\MIG-AUTH-001-ACTIVATION-REPORT.md`.

## I. Outstanding Gaps and Limitations
- **`AUTH-BATCH-001` open items:** no recovery path for an account with no verified contact (`RISK-AUTH-002`); SMS limits to close before it is enabled (`RISK-AUTH-001`); security notices have no live provider and no durable queue.
- **DEFERRED — production email and SMS provider selection** (Product Owner, 10 December 2026): not selected or approved; production/staging OTP and recovery remain `503` by design until then.
- **External identity providers:** no provider is configured and no IdP contract for trusting a provider-asserted verified email is approved; such a claim confers nothing (platform operators must verify the email in the app).
- **Synthetic `.test` addresses:** `email_validator` rejects the reserved `.test` TLD, so contact verification and sign-in refuse `@….test` emails (bootstrap's email check accepts them). Synthetic data uses `@synthetic.example`. A product decision is needed only if `.test` addresses must be supported.
- **Shared-IP limits in test runs:** registration and code-issue limiters count per client IP (e.g. 5 email registrations / 10 email codes per 5 minutes). Behind the local Next.js proxy every browser request shares one IP, so repeated acceptance runs against one stack hit the limits — working as designed; each acceptance run uses a fresh stack.
- **Delivery durability:** login-OTP and recovery messages are still sent in-process after the response (see API reference §11).

- **Authentication framework, open after `AUTH-PASS-003`:** independent assessment (`AUTH-030`, `AUTH-031`); live email and SMS qualification; mobile-number reassignment (`RISK-AUTH-001`); the decision to enable assisted recovery (`RISK-AUTH-002`); legal retention duties; individual operator host accounts and cross-environment secret separation; the intermittent mobile OTP sign-in test; `RISK-002` and `RISK-002-B`.

- **Found in the `AUTH-PASS-003` browser smoke, not changed:** staff with only a school-level role see "No Trusts to show" on `/trusts`, where invitations are accepted; accepting a mobile invitation leaves no confirmation on screen; a mobile-only member is listed as "Member N"; at 768px the staff table's Action column needs horizontal scrolling.

## J. Dependencies and Next Work
- Select and approve a production email/SMS provider (separately gated); then add a provider adapter behind the same interface. No further sign-in method work is pending for the foundation.

## K. Relevant Milestone History
See [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) (`AUTH-001`–`021`, `AUTH-SEC-003`, `AUTH-SEC-004`, `AUTH-JOURNEY-001`, `AUTH-JOURNEY-002`, `PLATFORM-OWNER-001`, `AUTH-CLOSURE-001`–`003`, `FOUNDATION-CLOSURE-002`, `PRIVACY-LEGAL-001-BE`, `AUTH-ROUTING-001-R2`).

- **`FOUNDATION-REGRESSION-REMEDIATION-001` (2026-12-14, Antigravity, accepted by Technical Architect for continued development):**
  - **Backend (`verify-environment.ps1`, disposable MariaDB `0025`):** `FakeEmailDeliveryAdapter` (`backend/tests/authn_support.py`) updated to implement `send_operator_invitation(...)` on the `@runtime_checkable` `EmailDeliveryAdapter` protocol; `tests/test_authn_accounts.py` and `tests/test_privacy_legal_001.py` (alongside `test_org_boundaries.py`, `test_suspension_review.py`, `test_foundation_fix_002.py`) passed **`311/311`** in focused verification while preserving missing-provider `503 EMAIL_PROVIDER_NOT_CONFIGURED` negative tests (`tests/test_authn_accounts.py:1722`).
  - **Frontend & Browser:** Vitest `465/465` (`27/27` files), `tsc` `0`, ESLint `0` errors / `0` warnings, `next build` (`63` routes); Playwright (`channel: "msedge"`, `-Turnstile`): `phase1-regression.spec.ts` (`8/8`), `auth.spec.ts` (`8/8`), `group-b.spec.ts` (`4/4`), `remediation-001.spec.ts` (`REM-01` empty `/dashboard` shell, `ProfileNameCard` save/reload, mobile `.pa-backdrop`; `REM-02` legal Back CTA & publishing), `closure-verification.spec.ts` (`6/6`), and `expanded-p5.spec.ts` (`3/3`).

## L. Maintenance Metadata
- **Last Updated:** 2026-12-17 | **Last Activity:** `SIGNIN-VERIFY-0041` (QA sign-in journeys on `0041`, `15/15`), reconciled by `PRE-COMMIT-DOCUMENTATION-RECONCILIATION-0041`. Previous: `PRE-COMMIT-DOCUMENTATION-RECONCILIATION-001` (`FOUNDATION-REGRESSION-REMEDIATION-001` accepted for continued development: `DEF-P1-001`, `DEF-P1-002`, `OBS-P1-001`, `REM-NEW-001`, `FakeEmailDeliveryAdapter` protocol alignment) | **Baseline:** `397de05` + uncommitted | **Workstream:** Authentication

## M. `AUTH-030` and `AUTH-031` (Pending; requirements as supplied 24 December 2026)

Recorded for the assessing agent. Neither is started or accepted. The supplied tracker criteria contain a duplicated `AC-04` and no `AC-02`; the requirements are listed without numbering so that none is invented or renumbered. The Product Owner's tracker is authoritative.

### `AUTH-030` — Independent authentication verification

- Real-browser journeys against the real Backend: username/password registration and sign-in, mobile OTP, email OTP, recovery, contact linking, invitation acceptance, session management, logout, Trust/School switching, failed sign-in.
- Both sign-in pages; the wrong page must sign the account out without access.
- Negative, replay, expiry, brute-force, concurrent redemption, wrong-purpose code, cross-account, cross-channel, cross-institution and privilege-escalation verification.
- Unauthorized requests refused without partial state change, information disclosure or an unauthorized session.
- Results checked through browser behaviour, HTTP responses, database state and security events.
- Each result labelled mocked, capture-only or live; mocked and capture-only never qualify a live provider.
- Main journeys also pass at phone width.
- Final verification against one recorded commit after prerequisite activities are accepted; later authentication changes require a rerun.
- Performed by an agent that did not write the implementation.
- Every failure reported with severity, including tests that pass only on retry.

### `AUTH-031` — Independent security and UAT readiness

- Independent review of `AUTH-001` to `AUTH-030` and `AUTH-032` to `AUTH-036` against the exact intended UAT commit and configuration.
- Database migration integrity and approved privileges.
- Regression results with run numbers and dates.
- OWASP ASVS 5.0 Level 2 controls classified met, not met or not applicable, with evidence (internal checklist, not certification).
- Dependency vulnerability scans no more than seven days old, every finding assessed.
- UAT configuration verified: real Turnstile keys, secure cookies, Valkey rate limiting, separate secrets, approved hostnames.
- Backup restoration and rollback rehearsal evidence.
- Severity classification, and closure or Product Owner risk acceptance for every finding. Critical findings must be closed and cannot be accepted.
- Open risks and non-live capabilities (email, SMS) identified with their UAT impact.
- A dated Product Owner go/no-go before authentication UAT.
