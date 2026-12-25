# School ERP — Foundation API Reference (Authentication and Trust)

> **INT-07 (18 December 2026).** The integrated Backend also serves the Student Foundation operations under `/api/v1/organizations/{organization_id}/schools/{school_id}/…`, described in [STUDENT-FOUNDATION-001.md](STUDENT-FOUNDATION-001.md) and `web/tests/contract/openapi.json`. They are Backend-only: no Frontend client exists. Nine component names that both sides used are now module-qualified in the contract; no existing request or response shape changed.

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

**Authority:** This is a consolidated implementation handover, not a product decision, approval-policy registry or production release authorization. Original AUTH and TRUST API sections are preserved in full below; any historical statement is subordinate to later approved product decisions and actual route contracts.

> **FOUNDATION-CLOSURE-002 — 10 December 2026 (Claude).** Adds `POST /auth/login/password` (unified password sign-in), `GET /auth/me` → `platform_activation_pending`, capture-only non-production email/SMS delivery, the `activate-owner` CLI, platform-authority gating on a verified owner email, and session revocation on operator deactivation / role revocation. No migration (head remains `0020`). Details in Part I §2, §2a and §9a below.

**Current revision state (reconciled 17 December 2026):** persistent `school_erp_dev` and the repository head are at **`0041`** (committed baseline `397de05`; `0036`–`0041` uncommitted). The Trust templates and Trust branding contracts below are activated on the development database; `web/tests/contract/openapi.json` synchronization for them and for the School Foundation routes is outstanding for the Frontend pass. *Historical status as recorded on 15 December 2026 (`INDEPENDENT-AUTHORITY-REMEDIATION-001`; persistent `school_erp_dev` then at `0026`; repository candidate head then `0027`; `web/` untouched):* Persistent `school_erp_dev` is at **`0026`** (`0026_authority_alignment_001.py`, activated 15 December 2026); repository Alembic head is **`0027`** (`0027_workspace_context_integrity.py`, rehearsed on disposable MariaDB). `INDEPENDENT-AUTHORITY-REMEDIATION-001` closed all 13 independent assessment findings (`F-01`–`F-13`), enforcing `X-Workspace-Context` across approval and support-grant routes (`F-01`), `CHOICE` + multi-school context isolation (`F-03`), durable/non-self `CampusAdministrator` delegation (`F-04`), `FOR UPDATE` Campus locking in `assign_campus` (`F-05`), `revoke_assignment` filter (`F-06`), `set_membership_status` TENANT-only enforcement (`F-09`), DB `UTC_NOW` timezone consistency (`F-10`), `WorkspaceContext` user-session FK & expiry index (`0027`, `F-11`), atomic `update_role_bundle` & strict `revoke_governing_principal_for_user` (`F-12`), and active-only `PlatformOperator` workspace entry (`F-13`). **Deferred Frontend Contract Sync (`F-07`/`F-08`):** [`web/tests/contract/openapi.json`](../web/tests/contract/openapi.json) was intentionally **not** updated (Frontend excluded); the live Backend OpenAPI schema is the authoritative contract, and Claude Code will regenerate `web/tests/contract/openapi.json` at the start of its consolidated Frontend assignment.
- **Implemented HTTP endpoints:** Auth/session/workspaces/profile (`GET /auth/workspaces`, `POST /auth/workspaces/select`, `PATCH /auth/me/profile`), Trust/School CRUD (`GET/PATCH /organizations/{id}/schools/{school_id}` with `timezone` override), Campus, Shared-Campus Delegation & Assignment APIs (`/organizations/{id}/campuses*`, `/organizations/{id}/campuses/{campus_id}/administrators*`, `/organizations/{id}/campus-assignments*`, `/organizations/{id}/schools/{school_id}/campuses*`, `/organizations/{id}/schools/{school_id}/campus-assignments*`), School-owned Roles & Governing Principals (`/organizations/{id}/roles*`, `/organizations/{id}/schools/{school_id}/governing-principals*`), School Staff Removal (`/organizations/{id}/schools/{school_id}/members/{id}/remove`), Legal/Privacy (`/legal/*`, `/account/*`, `/organizations/{id}/privacy-requests*`, `/platform/legal/*`, `/platform/privacy-requests*`), and Platform Administration (`/platform/*`).
- **Internal service-only functions (no HTTP API or UI exposed):** `add_member`/`new_member`.
- **Unimplemented HTTP/UI capabilities:** Remaining School settings, academic structure configuration, and Frontend UI/contract sync for `SCHOOL-FOUNDATION-003` & `AUTHORITY-ALIGNMENT-001` APIs ([SCHOOL-FOUNDATION.md](completed-work/SCHOOL-FOUNDATION.md)).
- **Historical API descriptions:** Original AUTH and TRUST API sections (Parts I–III) are preserved below; any historical status notes are subordinate to this `0025` summary and [`web/tests/contract/openapi.json`](../web/tests/contract/openapi.json).

> **PRIVACY-LEGAL-001-BE — 11 December 2026 (Claude).** Adds Part III (26 paths), optional `legal_acceptances` on the three registration requests, permissions `privacy_request.view` / `privacy_request.manage`, platform roles `PLATFORM_LEGAL_EDITOR`, `PLATFORM_LEGAL_PUBLISHER`, `PLATFORM_PRIVACY`, and migration `0021`. Role-assignment routes check permission before revealing the Super Administrator role (§15). Frontend integration completed in `PRIVACY-001-FE-03-FE-04` and verified in `FOUNDATION-REGRESSION-REMEDIATION-001`.
>
> **PLATFORM-BACKEND-001–003 — 13 December 2026.** Adds Platform Administration endpoints (`PLAT-024`, `PLAT-026`, `PLAT-027`, `PLAT-028`) under `/api/v1/platform` (`GET /organizations/{id}/administrator-invitations`, `/operator-invitations` CRUD/resend/revoke/accept, `/operators/{id}/{activate,suspend}`, `/roles`, `/operators/{id}/roles/{grant,revoke}`), plus `support_access_grant.starts_at_explicit` (`0023`) and `platform_operator_invitation*` (`0024`).
>
> **PLATFORM-BACKEND-004 & PLATFORM-COMPLETION-001 & PLATFORM-AUDIT-REMEDIATION-001 — 14 December 2026.** Completes Platform Administration APIs under `/api/v1/platform`: `GET /security-events` (`PLAT-032`), `/emergency-suspensions` & paginated `/emergency-suspensions/overdue` (`PLAT-034`, `A02-08`), `/operators/{id}/recovery-{status,reset}` & `/recovery-cases` (including `POST /recovery-cases/{id}/execute`, `PLAT-030`, `A02-11`), `POST /operator-invitations/{id}/retry-delivery` (`A02-01`), `GET /support-grants?state=` (`A02-06`), `GET /approvals` with derived `EXPIRED` status (`PLAT-035`, `A02-04`), and shared `_date_range` `date.max` validation (`A02-09`). Authoritative consolidated OpenAPI contract is synchronized at [`web/tests/contract/openapi.json`](../web/tests/contract/openapi.json).

> **`AUTH-PASS-003` — 24 December 2026 (developer-verified, not accepted).** New public reads: `GET /api/v1/auth/capabilities` → `{email_codes, mobile_codes, sms_recovery, assisted_recovery}` (booleans only; `no-store`; advisory, every restriction is still enforced by the operation itself) and `GET /api/v1/auth/recovery/assisted/current` → `{case_number, expires_at}` (nulls when the browser holds nothing or the feature is off; reads only the cookie). New: `POST /api/v1/auth/recovery/assisted/discard` (pre-auth CSRF, rate limited) cancels the held case and clears the cookie. **Changed (breaking):** `.../assisted/request` no longer returns `device_secret` and `.../complete` no longer accepts it; the credential is the `school_erp_recovery` cookie (HttpOnly, SameSite=Strict, Secure where cookies are secure, path `/api/v1/auth/recovery/assisted`, 24 hours). The Platform Operator invitation email links to `/platform/invitations/accept#token=`.
>
> **`AUTH-BATCH-003` — 24 December 2026 (developer-verified, not accepted; migration `0053` candidate).** Public, pre-auth CSRF: `POST /api/v1/auth/activation/start` `{email}` → `202` generic; `POST /api/v1/auth/activation/complete` `{token | email+otp_code, first_name, last_name, password, password_confirmation, legal_acceptances?}` → `201`; `POST /api/v1/auth/password/forgot` gains `method: LINK|CODE`; `POST /api/v1/auth/password/recovery/verify` `{identifier, otp_code}` → `{reset_token}`; `POST /api/v1/auth/recovery/assisted/request` `{identifier}` → `{case_number, device_secret}` and `.../complete` (`404` while disabled). Session, CSRF and fresh reauthentication: `POST /api/v1/organizations/{organization_id}/recovery-cases/{case_number}/{verify|approve|cancel}` (verify and both approvals require the checked person's `membership_id`; verify also `identity_method`, `evidence_reference`); `POST /api/v1/platform/recovery-cases/{case_number}/approve`; `POST /api/v1/organizations/{organization_id}/members/invitations/{invitation_id}/notify` (5-minute cooldown, five sends). `GET /api/v1/auth/contacts` adds `reauthentication_methods` and `password_change_methods`. Registration code requests no longer report a provider failure (`503` only when no provider is configured).
>
> **`AUTH-BATCH-003-R1` (not accepted).** New: `POST /api/v1/invitations/{invitation_id}/mobile-code`; `GET /api/v1/organizations/{organization_id}/recovery-cases` and `.../{case_number}`; `GET /api/v1/platform/assisted-recovery-cases` and `.../{case_number}`. Changed: `activation/start` and `activation/complete` accept `mobile_number`; member and administrator invitations accept `invited_mobile`; `accept` by id takes `mobile_code`; `recovery/assisted/complete` takes `username`; SMS password recovery is not sent. Details: [AUTHENTICATION-OPERATIONS.md](AUTHENTICATION-OPERATIONS.md) section 11.
>
> **`AUTH-PASS-001` (not accepted).** New: `POST /api/v1/platform/assisted-recovery-cases/{case_number}/cancel`. Changed: `GET /invitations/mine` returns only `id`, `expires_at`, `state`, `requires_mobile_code` for a mobile invitation; `POST /invitations/{invitation_id}/mobile-code` with `mobile_code` returns the invitation (`200`).
>
> **`AUTH-BATCH-002` — 24 December 2026 (developer-verified, not accepted).** Read-only, Platform Owner and Security roles (`403` otherwise, `401` without a session): `GET /api/v1/platform/security-alerts` → `items[]` of `alert, user_id, count, threshold, window_minutes, first_at, last_at`; `GET /api/v1/platform/authentication-maintenance?limit=` → `items[]` of `ran_at, outcome, detail`. Any route may answer `503 SERVICE_UNAVAILABLE` when the database is unreachable. See [AUTHENTICATION-OPERATIONS.md](AUTHENTICATION-OPERATIONS.md).

> **16 December 2026 — Backend `0029`–`0035` (activated on `school_erp_dev`, not accepted).** Part VII records the `SCH-021`–`SCH-035` routes and the behaviour changes made since Part VI. This supersedes the revision figures in the status paragraph above: repository head and persistent `school_erp_dev` both `0035`. [`web/tests/contract/openapi.json`](../web/tests/contract/openapi.json) is **not** synchronized with these routes; the live Backend OpenAPI schema is authoritative until the Frontend pass regenerates it.

## Navigation

- Part I: Authentication routes, CSRF, OTP, recovery, contacts, sessions and invitations.
- Part II: Organizations, Trusts, standalone schools, support grants and approvals.
- Part III: Legal documents, notices, consent and data-rights requests (PRIVACY-LEGAL-001-BE).

---

## Part I — Authentication API (preserved source)

## Authentication API handover (backend, AUTH-SEC-003)

**Status: documentation of existing backend behaviour. Not a product decision.**
Items marked *PROPOSED* are engineering proposals awaiting Product Owner approval.
Base path: `/api/v1`. All bodies are JSON. Cookies are `HttpOnly`, `SameSite`, `Secure` (non-development).

### 1. Conventions every client needs

| Topic | Behaviour |
|---|---|
| Session | Cookie `school_erp_session` (opaque, server-side session). Never readable by JS. |
| Session CSRF | `GET /auth/csrf` (needs a session) returns `csrf_token`; send it as header `X-CSRF-Token` on every authenticated `POST`. Missing/invalid -> `403 CSRF_INVALID`. |
| Pre-auth CSRF | `GET /auth/login/csrf` sets cookie `school_erp_login_csrf` and returns `csrf_token` (valid 15 min). Send the token as `X-CSRF-Token` with the cookie on every **public mutation**: login (username/OTP verify), register (username/mobile/email and their OTP/verify), login-OTP request, password forgot/reset. Public read-only `POST /auth/username-availability` needs no CSRF (rate limited). |
| Error envelope | Every error (incl. 404, 405, 422, 429, 500, 503) is `{"code","message","details","correlation_id"}`. `correlation_id` equals response header `X-Correlation-ID`; a client may send its own `X-Correlation-ID` (8-64 chars `A-Za-z0-9._-`), otherwise one is generated. 500 bodies are generic; show the `correlation_id` to support. Validation errors are `422 VALIDATION_ERROR` with sanitised `details` (submitted secrets are never echoed). |
| Rate limits | `429 RATE_LIMITED` (or `OTP_COOLDOWN`) with `Retry-After`. Limiter outage fails closed: `503 RATE_LIMITER_UNAVAILABLE`. |
| Caching | Auth responses send `Cache-Control: no-store`. Since `SECURITY-FOUNDATION-001` every API response does. |
| Bot check (`SECURITY-FOUNDATION-001`) | When the API runs with `SCHOOL_ERP_TURNSTILE_MODE=enforce` (mandatory in staging/production), these routes also need header `X-Turnstile-Token` carrying a fresh, single-use Cloudflare Turnstile token for the stated action: `POST /auth/login/password` and `/login/username` (`login`), `/login/email/otp` and `/login/mobile/otp` (`login`), `/register/username`, `/register/email/otp` and `/register/mobile/otp` (`register`), `/password/forgot` (`password_recovery`). Checked after pre-auth CSRF and before anything else. Missing → `403 BOT_CHECK_REQUIRED`; invalid, expired, reused, wrong hostname or wrong action → `403 BOT_CHECK_FAILED` (generic message); Cloudflare unreachable or misconfigured → `503 BOT_CHECK_UNAVAILABLE` (never a silent bypass); more than 10 refused tokens per client in 5 min → `429 RATE_LIMITED`. Authenticated routes never need it. Details: [APPLICATION-SECURITY.md](APPLICATION-SECURITY.md) §2. |
| Security headers (`SECURITY-FOUNDATION-001`) | Every API response sends `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`/`-Resource-Policy: same-origin`, and HSTS in staging/production only. `/docs` and `/redoc` are disabled in staging/production. |

### 2. Login

| Method / path | Notes |
|---|---|
| `POST /auth/login/password` | **New (AUTH-CLOSURE-001).** `{identifier_type: "username"\|"email"\|"mobile", identifier, password, next?}` with the pre-auth CSRF pair (`GET /auth/login/csrf`). `email` and `mobile` match only a **verified** email / mobile (`user_account.verified_email` / `verified_mobile`); an unverified contact never signs in. The client states the type, so an all-digit username is never confused with a mobile number. `200` session object + session cookie; `next` is honoured only as a same-site relative path. Every failure is the uniform `401 INVALID_CREDENTIALS` ("Invalid sign-in details or password."). Unknown `identifier_type` or extra fields → `422`. Failures are rate limited per (client, identifier) and **per account across all of its identifiers** (a wrong password via the username also counts against the same account's email and mobile). Security event `auth.login.password.{username\|email\|mobile}`. |
| `POST /auth/login/username` | **Kept for backward compatibility** (same behaviour, now delegating to the shared password path with `identifier_type=username`). The web client uses `/auth/login/password`. `{username,password}` -> `200` session object, sets session cookie. Failures are uniform `401 INVALID_CREDENTIALS` (unknown user, wrong password, inactive, suspended, no password all look the same). |
| `POST /auth/login/mobile/otp` | `{mobile_number}` -> **`202 {"status":"OTP_REQUESTED", masked_mobile, expires_at, resend_available_at, message}`**. Identical for known, unknown and cooling-down numbers. It does **not** assert that an SMS was sent. |
| `POST /auth/login/mobile/verify` | `{mobile_number,otp_code}` -> `200` session. Wrong, expired, used, unknown-number and no-pending-code all give the **same** `401 INVALID_CREDENTIALS` ("Invalid mobile number or verification code."); login verify never returns `INVALID_OTP`. *Corrected FOUNDATION-CLOSURE-001: this row previously said `401 INVALID_OTP`; verified against the running backend.* Repeated wrong codes -> `429` with `Retry-After` (observed 300 s). |
| `POST /auth/login/email/otp` / `.../email/verify` | Same contract as mobile, with `email` (verify failure is `401 INVALID_CREDENTIALS`). An email that is not a **verified** contact of an account receives no code, with the identical `202` response. |
| `GET /auth/login`, `POST /auth/callback` | External identity-provider flow; `503 IDP_NOT_CONFIGURED` until an IdP is configured. |
| `POST /auth/logout` | Session CSRF. |
| `GET /auth/session`, `GET /auth/me`, `GET /auth/csrf` | Current session / user / CSRF token. `GET /auth/me` now includes **`platform_activation_pending: bool`** (OWNER-ACTIVATION-001): `true` for an active platform operator with **no verified email on the account, whatever the sign-in method** (password, mobile OTP or external identity provider; an IdP `email_verified` claim does not count — no approved IdP contract, fail closed). While pending, `platform_roles` is `[]`, every platform action is `403` with reason `PLATFORM_ACTIVATION_PENDING`, and no support grant is honoured. The web client sends such a user to `/account/contacts` to verify the email. |

Session object (`GET /auth/session`, login responses): `id, status, issued_at, last_activity_at, expires_at, idle_expires_at, auth_method (PASSWORD|MOBILE_OTP|EMAIL_OTP|EXTERNAL_IDP), reauthenticated_at, reauth_expires_at, reauth_fresh, redirect_to`.

### 3. Registration (staff-managed product; these are the identity-creation primitives)

| Path | Notes |
|---|---|
| `POST /auth/username-availability` | `{username}` -> `{available}`. No CSRF. |
| `POST /auth/register/username` | Pre-auth CSRF. `201`, **no session is issued**. Duplicate -> `409`. |
| `POST /auth/register/mobile` -> `/register/mobile/otp` -> `/register/mobile/verify` | Intent (15 min) -> OTP issue/resend -> verify; verify creates the account (no auto-login). |
| `POST /auth/register/email` -> `/register/email/otp` -> `/register/email/verify` | Same shape for email. |

Registration verify bodies are `{intent_token, otp_code}` (not the mobile number/email; extra fields are `422`), and a wrong/expired code there is `401 INVALID_OTP` (unlike login). Registration OTP endpoints return `OTP_SENT` and may return `503` provider errors. A contact that already belongs to an account gets the same responses and cooldown, but no code is sent (`AUTH-BATCH-001`). OTP: 6 digits, valid 5 min, 5 attempts, 60 s resend cooldown (`429 OTP_COOLDOWN` + `Retry-After`; a new issue supersedes the previous code).

### 4. Password recovery and change

* `POST /auth/password/forgot` `{identifier, channel?: "EMAIL"|"SMS"}` -> always `202` with a generic message (known, unknown, cooling-down, or provider failure look identical). `channel` picks which verified contact receives the message (default: email first); a verified email is used whenever one exists, even if `SMS` is asked for. Recovery token valid 30 min, 60 s cooldown, single use, delivered out of band only. `503 RECOVERY_PROVIDER_NOT_CONFIGURED` only when the needed delivery provider does not exist (deployment state, account-independent).
* `POST /auth/password/reset` `{token,new_password,new_password_confirmation}` -> `200 PASSWORD_RESET`, revokes all sessions and workspace tokens, notifies the verified contacts, no auto-login. Used/expired/superseded token -> `401 INVALID_RECOVERY_TOKEN`.
* `POST /auth/password/change` (session CSRF) `{new_password,new_password_confirmation}` plus **exactly one** proof: `current_password`, or `otp_channel` with `otp_code` from `POST /auth/password/change/otp` `{channel}` (`202 OTP_REQUESTED`). Keeps the current session, revokes the others and their workspace tokens, invalidates pending recovery tokens and notifies the verified contacts. Wrong proof -> `403 INVALID_CURRENT_PASSWORD` or `INVALID_OTP`.
* Password rules: 12-128 chars, not equal to/containing the username or name, common passwords rejected (`422`).

### 5. Reauthentication and persisted freshness

There is no TOTP, authenticator-app or MFA step-up anywhere in the product (AUTH-SEC-004). Sensitive self-service actions rely on a fresh proof of identity instead:

* `POST /auth/reauthenticate` (session CSRF) takes **exactly one** proof: `{password}` **or** `{otp_channel: "EMAIL"|"SMS", otp_code}`. Success stores `last_reauthenticated_at` in the database and returns the session object. Both or neither -> `422`. Wrong password -> `403 INVALID_CREDENTIALS`; wrong/used/expired code -> `403 INVALID_OTP`.
* `POST /auth/reauthenticate/otp` `{channel: "EMAIL"|"SMS"}` (session CSRF, `202 OTP_REQUESTED`) sends a one-time code to the account's **own verified** email or mobile. The destination is never taken from the client. No verified contact on that channel -> `403 REAUTH_CONTACT_UNAVAILABLE` (nothing is sent). Same 6-digit / 5-minute / 5-attempt / 60-second-cooldown rules as login OTP; codes are single use.
* Accounts without a password (mobile/email-OTP or IdP-only accounts) get `403 REAUTH_PASSWORD_UNAVAILABLE` from the password route; they use the code route above (or sign in again).
* Freshness = latest of login time and last reauthentication, valid 15 min (`reauth_fresh`, `reauth_expires_at`). Adding, replacing or removing a verified contact, ending **another** session, and the platform operator recovery reset return `403 REAUTHENTICATION_REQUIRED` when stale, with nothing changed. Client flow: call `/auth/reauthenticate` (or request a code, then submit it) and retry once. Reauthentication and password-change codes work only for their purpose and the session that requested them. Lifting an emergency suspension and creating, deciding or executing a recovery case need the same freshness; imposing a suspension does not. A suspension permanently ends the account's sessions. An SMS sign-in is not fresh proof, and SMS cannot reauthenticate or change a password (`403 STRONGER_PROOF_REQUIRED`), when the account has a verified email or a password. SMS codes are off in `production` and `staging`. Full matrix and endpoint inventory: [AUTHENTICATION-API-SECURITY.md](AUTHENTICATION-API-SECURITY.md).

### 6. Authorization on privileged routes (no MFA)

Every non-public route requires an authenticated server-side session; every mutating route also requires the session CSRF token; organization routes additionally enforce permission and scope (tenant, school) in the service layer, and support-grant reads validate the grant. Holding a session never implies permission: a caller without the permission is still refused. `tests/test_route_security_structural.py` fails if a route is added without these guards or if any MFA dependency/route returns.

### 7. Verified contact linking
`GET /auth/contacts` (masked, verified status, `has_password`); `POST /auth/contacts/{email|mobile}/link` then `/verify` (OTP, same limits as login OTP; fresh reauth required at both steps). Send `replace: true` on both to change an already verified contact (without it: `409`). A contact held by another account is not reported at `/link` (`202`); `/verify` with the right code returns a generic `409`. `POST /auth/contacts/{email|mobile}/remove` removes one; `409 CONTACT_REMOVAL_WOULD_LOCK_OUT` if no other way to sign in would remain, `409 OPERATOR_EMAIL_REQUIRED` for a platform operator's email. A change or removal retires the old contact's codes and pending recovery tokens, revokes every other session and its workspace tokens, is audited, and queues security notices.

### 8. Sessions
`GET /auth/sessions` -> `{items:[{id,status,auth_method,reauthenticated_at,issued_at,last_activity_at,expires_at,is_current}],total}` (idle-expired sessions excluded). `POST /auth/sessions/{id}/revoke` -> `{id,status:"REVOKED",already_revoked}`; ending a session other than the current one needs fresh reauth; repeating is idempotent; another user's session is `404`.

Request rules (`AUTH-025`): bodies on `/auth` and `/invitations` are JSON only (`415 UNSUPPORTED_MEDIA_TYPE`), at most 16 KiB (`413`); a browser request marked cross-site is refused (`403 CROSS_SITE_REQUEST`); `POST /invitations/check` is rate limited (`429`).

### 2a. Platform Owner credential activation (CLI only — OWNER-ACTIVATION-001)

There is **no HTTP route** to create or activate a platform owner. After `python -m app.platform.cli bootstrap --email <owner email>`, an operator with migrator credentials runs `python -m app.platform.cli activate-owner --user-id <id> --username <username>` and types the password twice at a hidden prompt (or pipes one line to `--password-stdin` for automation; a UTF-8 byte-order mark from Windows PowerShell is ignored). The command refuses: no terminal and no `--password-stdin`; a password that fails the policy; an account that is not an active operator with an active `PLATFORM_OWNER` role; an account with any tenant membership; an existing credential; a username taken by someone else. It never verifies the email: platform authority starts only when the owner verifies that email in the app (`/account/contacts`). Audit: `platform.owner_credentials_set` (no secret recorded). **`activate-operator` (PLATFORM-ACCOUNT-001, 11 December 2026)** does the same for an operator holding any active platform role (e.g. Legal Editor / Legal Publisher added with `add-operator`), with the same refusals plus *no active role*; it grants no role, never replaces a credential and never verifies the email. Audit: `platform.operator_credentials_set` (role codes, no secret). No HTTP contract changed.

Operator lifecycle (same release): `set_operator_status(..., INACTIVE)` and `revoke_operator_role(...)` now revoke every active session of that operator in the same transaction (`auth_session.revoked_all`, reasons `OPERATOR_DEACTIVATED` / `PLATFORM_ROLE_REVOKED`). The last-active-owner guard is unchanged.

### 9. Provider-unavailable responses
`503 SMS_PROVIDER_NOT_CONFIGURED`, `503 EMAIL_PROVIDER_NOT_CONFIGURED`, `503 RECOVERY_PROVIDER_NOT_CONFIGURED`, `503 IDP_NOT_CONFIGURED` (no provider wired), `503 SMS_DELIVERY_FAILED` / `EMAIL_DELIVERY_FAILED` (registration/contact flows only), `503 RATE_LIMITER_UNAVAILABLE`. Login OTP and password recovery never reveal delivery failure.

### 9a. Non-production capture-only delivery (AUTH-CLOSURE-002)

`SCHOOL_ERP_DELIVERY_CAPTURE=memory|file` wires capture-only `EmailDeliveryAdapter` / `SmsDeliveryAdapter` implementations (`app/authn/delivery_capture.py`) that **record** OTPs and recovery links instead of delivering them (provider name `DEV_CAPTURE_NOT_DELIVERED`). Unset = disabled (the default; OTP/recovery stay `503 *_PROVIDER_NOT_CONFIGURED`). Allowed only when `SCHOOL_ERP_ENV` is `development` or `test`; any other environment (staging, production, unknown) refuses to start with `SecurityConfigurationError`. `file` mode also requires `SCHOOL_ERP_DELIVERY_CAPTURE_DIR` (existing absolute directory whose name contains the run id) and `SCHOOL_ERP_DELIVERY_CAPTURE_RUN_ID` (≥ 8 alphanumerics); each line of `outbox.jsonl` carries the run id. There is **no HTTP endpoint** that exposes captured messages; tests read the per-run file. The secret never appears in logs or `repr`. A startup warning names the mode without secrets.

### 10. Removed: privileged MFA (AUTH-SEC-004)

The previously proposed privileged-MFA matrix, the `/auth/mfa/*` routes, `MFA_ENROLLMENT_REQUIRED` / `MFA_STEP_UP_REQUIRED` / `MFA_REMOVAL_RESTRICTED` errors, the `mfa_*` session fields and the `SCHOOL_ERP_MFA_KEY*` configuration no longer exist. Migration `0017` drops `mfa_factor`, `auth_session.mfa_method` and `auth_session.mfa_verified_at` (it refuses to run if enrolled factors exist unless `SCHOOL_ERP_APPROVE_MFA_DATA_RETIREMENT=1` records the approval). Historical audit rows are untouched. Frontend must not call or render anything MFA related.

### 11. Known limitations (not frontend blockers)
* Login-OTP and recovery messages are sent in-process after the response. A crash between commit and send loses that one message (the user retries). Production needs durable delivery and an account-enumeration timing assessment.
* Expired challenge rows are tidied by `python -m app.authn.maintenance`, which a MariaDB-backed scheduler must call (none exists yet). Expiry is enforced at every verify regardless.

See also Part II of this document (formerly `docs/TRUST-API-HANDOVER.md`) for organizations, schools, onboarding, support grants and approvals.

### Invitations addressed to a verified email (FOUNDATION-FIX-002)

- `GET /api/v1/invitations/mine` (session, `no-store`): invitations addressed to the signed-in account's **verified** login email. An unverified or username-only account sees none.
- `POST /api/v1/invitations/{invitation_id}/accept` (session + CSRF): accepts one. `403` for any account whose verified email is not the addressee (identical for unknown ids); `409` for expired/withdrawn/used invitations, an inactive Trust, a suspended membership or a platform operator. Returns the same body as `POST /invitations/accept`.
- The token endpoints `/invitations/check` and `/invitations/accept` are unchanged. No login, OTP, password, session or CSRF behaviour changed.

---

## Part II — Trust API (preserved source)

## Trust Foundation API handover (backend, FOUNDATION-FIX-001)

**Status: documentation of existing backend behaviour for frontend developers and agents. Not a product decision.**
Base path `/api/v1`. Session, CSRF, error envelope, rate limits: see Part I section 1 of this document (formerly `docs/AUTH-API-HANDOVER.md`; unchanged).

### 1. Cross-cutting rules

| Topic | Behaviour |
|---|---|
| Session / CSRF | Cookie `school_erp_session`; every authenticated `POST`/`PATCH` needs `X-CSRF-Token` (from `GET /auth/csrf`), else `403 CSRF_INVALID`. |
| `Idempotency-Key` | Header, 1-128 chars. **Required** on `POST /organizations/standalone-school` and `POST /organizations/{id}/support-grants` (missing -> `422`). Optional on `POST /organizations/{id}/approvals` (without it, no replay protection). Same key + same body returns the original result (`201` again, same ids). Same key + different body -> `409 CONFLICT`. Generate one per user intent (e.g. a UUID when the form opens) and reuse it for retries. |
| `X-Support-Grant-Id` | Platform operators only. Required to act inside a customer organization; names an ACTIVE grant covering the route's action and scope. Without it, tenant routes answer `403`. Not used by ordinary tenant users. |
| Pagination | `?limit=` (1-100, default 50) and `?offset=` (>=0). Envelope `{items, total, limit, offset}`. `total` counts only rows the caller may see. Order is stable (schools by code; approvals newest first). |
| Tenant isolation | A user only ever sees organizations they are members of. Another tenant's ids answer `403`/`404` (never a count or a name). Never send `organization_id` in a body; it is the path. Extra body fields are rejected `422`. |
| Platform operators | Platform staff have no implicit tenant rights. Tenant routes refuse them unless a customer-created support grant is presented. |
| Authorization | Role grants are organization-wide or per school. School-scoped users see and change only their schools. Do not hide UI from role names; use `/auth/me` and `403` responses. |

### 2. Identity and memberships

`GET /auth/me` -> `memberships[]` each with `organization_id`, `organization_type` (`TRUST` or `STANDALONE_SCHOOL`; **new**), roles and school scopes. Use `organization_type` to decide whether to show Trust (multi-school) or single-school navigation.

### 3. Organizations

| Method / path | Purpose |
|---|---|
| `POST /organizations` | Platform Owner: create a **Trust** (`organization_type` may only be `"TRUST"`). Standalone schools are refused here (`422`). |
| `GET /organizations`, `GET/PATCH /organizations/{id}` | List (own memberships) / read / update. `OrganizationOut` now includes `onboarding_status` (`PENDING`\|`COMPLETE`). |
| `POST /organizations/{id}/deactivate` , `/activate` | Platform Owner. Activation of an organization whose onboarding is `PENDING` is refused `409`. |
| `GET/POST /organizations/{id}/super-admins...` | First administrator, invitations, revoke (unchanged). |
| `/members`, `/roles`, `/permissions`, `/role-assignments` | Staff, roles and assignments (unchanged). |

### 4. Standalone-school onboarding (F-01)

`POST /organizations/standalone-school` (Platform Owner only) body `{school_code, legal_name, display_name, timezone, contact_email?, contact_phone?}`, header `Idempotency-Key` **required**. Response `201 {organization, school}`.

Guarantees:
1. Authorization, then **all fields validated before any write**; invalid input (`422`) creates nothing.
2. Least privilege forbids one database transaction (the authority and application database roles hold different rights), so onboarding is a persisted, resumable state machine: organization is born `status=INACTIVE, onboarding_status=PENDING` -> school created -> organization set `ACTIVE, COMPLETE`. A PENDING organization is never operational: no administrator can be appointed, it cannot be activated by the generic activate route, and the database refuses `ACTIVE`+`PENDING`.
3. **If a request fails midway, retry with the same `Idempotency-Key`**; it resumes and finishes with no duplicate organization or school. If the key is lost, retrying the identical details adopts the unfinished organization.
4. Concurrent submissions with one key are single-flight (unique key column); all get the same result.
5. Re-submitting a school code that already belongs to a completed standalone organization -> `409`.
6. All steps are audited (`organization.onboarding_started`, `school.standalone_initialized`, `organization.onboarding_completed`).

### 5. Schools (F-06, F-10)

| Method / path | Notes |
|---|---|
| `GET /organizations/{id}/schools` | Paginated. Organization-wide users see all schools; school-scoped users only theirs. |
| `GET /organizations/{id}/schools/{school_id}` | `404` if not visible. |
| `POST /organizations/{id}/schools` body `{school_code, legal_name, display_name}` -> `201` | Needs `school.manage` at organization level. Duplicate code -> `409`. |

`SchoolOut`: `id, organization_id, school_code, legal_name, display_name, status, ...`.

**Single-school invariant.** A `STANDALONE_SCHOOL` organization owns **exactly one** school; creating another returns `409`. Enforced in the database (composite foreign key copying the organization type to the school plus a unique key on a generated slot), so no application path can bypass it. Trusts are unlimited.

### 5a. Campuses and School–Campus Assignments (`SCHOOL-FOUNDATION-003`)

| Method / path | Notes |
|---|---|
| `GET /organizations/{id}/campuses` | `?status=ACTIVE\|INACTIVE&limit=&offset=`. Requires `campus.view`. Org-wide viewers see all campuses; school-scoped viewers see only campuses associated with their permitted school(s) (`SchoolCampusAssignment.status == ACTIVE`). |
| `POST /organizations/{id}/campuses` | Body `{name, campus_code?, address?}` -> `201 CampusOut`. Requires org-wide `campus.manage`. Duplicate `campus_code` -> `409`. |
| `GET /organizations/{id}/campuses/{campus_id}` | Requires `campus.view` (404 if not found or not visible). |
| `PATCH /organizations/{id}/campuses/{campus_id}` | Body `{expected_row_version, campus_code?, name?, address?, status?}`. Requires org-wide `campus.manage`. Stale `expected_row_version` -> `409`. Setting `INACTIVE` preserves historical assignments. |
| `GET /organizations/{id}/schools/{school_id}/campuses`, `.../{campus_id}` | Currently active campuses for `school_id` as of the school's effective timezone (`school.timezone or organization.timezone`). Requires `campus.view` for `school_id`. |
| `POST /organizations/{id}/schools/{school_id}/campuses` | Body `{name, campus_code?, address?, starts_on?, ends_on?}` -> `201 CampusOut`. Atomically creates Campus and initial `SchoolCampusAssignment` for `school_id` (`campus.manage` + `campus_assignment.manage`). |
| `POST /organizations/{id}/schools/{school_id}/members/{membership_id}/remove` | Revokes active `SCHOOL`-scoped role assignments for `school_id` only (`membership.manage` + `role.assign`), preserving other Schools' assignments and `OrganizationMembership`. Refuses Governing Principals without `school_principal.manage`. |
| `GET/POST /organizations/{id}/schools/{school_id}/governing-principals`, `POST .../{assignment_id}/revoke` | Protected Governing Principal appointment/revocation (`school_principal.manage` required). |
| `GET /auth/workspaces`, `POST /auth/workspaces/select` | Workspace discovery and server-issued, session-bound `WorkspaceContext` (`X-Workspace-Context` header). |
| `GET /organizations/{id}/campus-assignments`, `GET /organizations/{id}/schools/{school_id}/campus-assignments` | `?school_id=&campus_id=&status=ACTIVE\|CANCELLED&timeframe=CURRENT\|FUTURE\|HISTORICAL\|ALL&as_of=YYYY-MM-DD&limit=&offset=`. Requires `campus.view`; school-scoped callers see only their permitted school(s). Half-open `[starts_on, ends_on)` semantics; `CURRENT`/`FUTURE`/`HISTORICAL` without `as_of` use `organization.timezone` local date. |
| `GET /organizations/{id}/campus-assignments/{assignment_id}` | Requires `campus.view` for the assignment's school (404 otherwise). |
| `POST /organizations/{id}/schools/{school_id}/campus-assignments` | Body `{campus_id, starts_on, ends_on?}` -> `201 SchoolCampusAssignmentOut`. Requires org-wide `campus_assignment.manage`. Locks `school` row; refuses overlap (`409`), inactive school/campus (`409`), or `ends_on <= starts_on` (`422`). |
| `POST /organizations/{id}/schools/{school_id}/campus-assignments/{assignment_id}/end` | Body `{ends_on, expected_row_version}` -> `200`. Requires org-wide `campus_assignment.manage`. Moves `ends_on` earlier while preserving historical record. |
| `POST /organizations/{id}/schools/{school_id}/campus-assignments/{assignment_id}/cancel` | Body `{expected_row_version}` -> `200`. Requires org-wide `campus_assignment.manage`. Sets `status = CANCELLED` without physical deletion. |

### 6. Support grants (F-08)

Customer-authorized, time-boxed, scoped, revocable, audited access for platform staff.

| Method / path | Notes |
|---|---|
| `POST /organizations/{id}/support-grants` | Body `{operator_user_id, reason, actions[], scope_type, school_id?, starts_at?, expires_at, renews_grant_id?}`; header `Idempotency-Key` required. Retries return the same grant. Grants can never be made by or for the same person, nor by platform staff (`403 SELF_GRANT_FORBIDDEN`); you cannot grant actions you do not hold. |
| `GET /organizations/{id}/support-grants` | Paginated. |
| `POST /organizations/{id}/support-grants/{grant_id}/revoke` | Response keeps the grant's real `actions` (previously blank). Takes effect immediately. |

Using a grant (verified in the browser acceptance run, FOUNDATION-CLOSURE-002): the platform operator names the grant on each request with the header **`X-Support-Grant-Id: <grant id>`**. Without the header, or after revocation/expiry, the organization's routes are refused; with it, only the granted actions in the granted scope are allowed (other actions and other organizations are refused, `403`/`404`). A platform operator whose email is not yet verified holds no support authority. There is no operator-side screen for working under a grant yet.

### 7. Approvals (F-02, F-03, F-05)

The server decides who may create and approve each request type. **The production registry currently has no approved types**, so `GET /organizations/{id}/approvals/types` returns `{items: [], total: 0}` (Admissions/Student/Fees policies are not invented here). `POST .../approvals` also accepts, as `request_type`, the `rule_code` of an active configured approval rule that governs the request; any other value returns `422`. Capacity plans raise their own request when submitted.

| Method / path | Notes |
|---|---|
| `GET .../approvals/types` | `{request_type, description, target_kinds, actions, scopes, default_validity_seconds?...}` per registered type. |
| `POST .../approvals` | Body `{request_type, target_kind, target_id?, requested_action, reason, scope_type, school_id?, payload?, expires_at?}`. **`required_permission` is no longer accepted** (`422`); the approver permission comes from the registry and is returned in the response. Requires the type's create permission. `expires_at` defaults to the policy default and is capped. |
| `GET .../approvals` | `?status=PENDING\|APPROVED\|REJECTED\|CANCELLED\|EXPIRED&school_id=&limit=&offset=`. Visible to the requester, holders of the approving permission (organization-wide or for that school), and the recipient of an approval delegation that covers the request. A caller with no authority gets `403`. |
| `GET .../approvals/{id}` | Request plus append-only `history`. |
| `POST .../approvals/{id}/approve`, `/reject` | `{remarks?}`. Requester cannot decide own request (`403 SELF_APPROVAL_FORBIDDEN`). Needs the approving permission at the request's scope, or an approval delegation under the request's rule; `409` when that rule no longer governs a delegated decision. |
| `POST .../approvals/{id}/cancel` | The requester, or a holder of the approving permission (not a delegate). `PENDING` only. This is how a requester withdraws: a linked capacity plan returns to `DRAFT`. |

Lifecycle: `PENDING -> APPROVED \| REJECTED \| CANCELLED \| EXPIRED`; an approved request may be marked executed exactly once by the owning module (backend-internal, not an HTTP route). A `PENDING` request past `expires_at` is **reported as `EXPIRED`** and cannot be decided, cancelled or executed; an expired approval cannot be executed. Decisions, cancellation and execution are refused (`409`) while the organization is inactive. Concurrent decisions: exactly one wins, the rest get `409`.

**Extension contract (backend):** a future module registers an `ApprovalPolicy` (type, target kinds, actions, create permission, approve permission, scopes, validity) in `app/approvals/policy.py` after Product Owner approval. Permissions are validated against the permission catalogue at registration.

### 8. Error codes used by these routes

`401` no session; `403` forbidden / `CSRF_INVALID` / `SELF_GRANT_FORBIDDEN`; `404` not found or not visible; `409` conflict (idempotency mismatch, duplicate, lifecycle, single-school); `422 VALIDATION_ERROR`; `429`; `503`.

### 9. Backend notes (not frontend work)

- **RESOLVED (RISK-003, FOUNDATION-FIX-002):** `POST /organizations/{id}/super-admins/first` now returns **201 with an `Invitation`** (`invited_email`, `status: PENDING`) and creates no account, membership or role. Appointing again while still pending supersedes (revokes) the earlier invitation; once an administrator has ever existed it returns 409. The addressed person, signed in with that **verified** email, lists `GET /invitations/mine` (states AVAILABLE/EXPIRED/REVOKED/ACCEPTED/ORGANIZATION_INACTIVE) and accepts with `POST /invitations/{id}/accept` (session + CSRF; 403 for anyone else, with no detail). Migration `0020` makes `user_invitation.invited_by_membership_id` nullable and adds `invited_by_user_id` (platform actor) with a check that one inviter is set; its downgrade refuses while platform-invited rows exist.

- Migration `0019` adds onboarding state and the single-school key; it refuses to run if a standalone organization already has more than one school (no data is deleted automatically) and its downgrade refuses while any onboarding is pending.
- Migration `0018` was made self-contained (no application imports) and its downgrade refuses to destroy approvals or standalone classification. DDL is unchanged.

---

## Part III — Legal and privacy API (backend, PRIVACY-LEGAL-001-BE)

Background, legal caveats and frontend sequencing: [`docs/PRIVACY-AND-DATA-PROTECTION.md`](PRIVACY-AND-DATA-PROTECTION.md). All paths are under `/api/v1`; every response is `Cache-Control: no-store`; errors use the standard envelope `{code, message, details, correlation_id}`.

### 1. Public (no session)
| Method and path | Result |
|---|---|
| `GET /legal/documents` | The seven public documents with their current published versions (summaries) |
| `GET /legal/documents/{code}?language=` | Current published version with `content` (Markdown, `content_format: text/markdown`) and `content_sha256`; 404 if none or internal |
| `GET /legal/documents/{code}/versions` | Published history, newest first (future-dated versions excluded) |
| `GET /legal/versions/{id}` | One published public version (drafts, discarded and internal versions: 404) |
| `GET /legal/registration-requirements?language=` | `requirements[]` (`document_code`, required `action`, current `version` or `null`), `publication_complete`, `enforced`, `activation_state` |
| `GET /legal/purposes` | Processing purposes: code, description, data categories, `processing_context`, `legal_basis`, `consent_required`, `optional`, notice document |

Render content as text-only Markdown; never inject it as HTML.

### 2. Registration
`POST /auth/register/username`, `/auth/register/mobile` and `/auth/register/email` accept optional `legal_acceptances: [{document_version_id, action: ACKNOWLEDGED|ACCEPTED}]` (max 10). Data Collection Notice and Privacy Policy are `ACKNOWLEDGED`; Terms of Service is `ACCEPTED`. In `optional` mode supplied items are validated and recorded; in `enforce` mode all three are required. Mobile and email flows validate at the start and record on completion.

| Code | HTTP | Meaning |
|---|---|---|
| `LEGAL_ACCEPTANCE_REQUIRED` | 422 | A required document is missing |
| `LEGAL_VERSION_INVALID` | 422 | Unknown, unpublished, internal version, or wrong action |
| `LEGAL_VERSION_OUTDATED` | 409 | A newer version is now current; refetch requirements |
| `LEGAL_PUBLICATION_PENDING` | 503 | Enforcement is on but required documents are not published |

### 3. Signed-in account (session + CSRF on writes)
| Method and path | Result |
|---|---|
| `GET /account/legal-status` | `action_required` and per-document `reason` (`NOT_YET_CONFIRMED`, `MATERIAL_CHANGE`) |
| `POST /account/legal-acceptances` | `{acceptances: [...]}` → `recorded[]` (idempotent; existing evidence is never overwritten) |
| `GET /account/consents` | Status per consent-based purpose: `NOT_GIVEN`, `GRANTED`, `WITHDRAWN`, plus `notice_updated` |
| `GET /account/consents/history` | Append-only events, oldest first |
| `POST /account/consents` | `{purpose_code, notice_version_id}`; notice must be current; 409 for purposes not based on consent |
| `POST /account/consents/{purpose_code}/withdraw` | Idempotent withdrawal |
| `POST /account/privacy-requests` | `{category, processing_context: PLATFORM_ACCOUNT\|INSTITUTIONAL, organization_id?, details, request_key?}` → 201; 404 if not a member of that organization; at most 10 open |
| `GET /account/privacy-requests`, `GET /account/privacy-requests/{id}` | Own requests only (others: 404); detail includes `history` |
| `POST /account/privacy-requests/{id}/withdraw` | `{expected_row_version}`; open requests only |
| `POST /account/privacy-requests/{id}/reply` | `{note, expected_row_version}`; `AWAITING_REQUESTER` → `IN_REVIEW` |

### 4. Institution handlers (`privacy_request.view` / `.manage`, organization-wide)
`GET /organizations/{org}/privacy-requests`, `GET /organizations/{org}/privacy-requests/{id}` (includes requester name and login email), `POST /organizations/{org}/privacy-requests/{id}/transition` `{to_status, note?, expected_row_version}`. A note is required for `RESOLVED`, `REJECTED` and `AWAITING_REQUESTER`. Handling your own request: 403 `SELF_HANDLING`. Platform operators: 403.

### 5. Platform operators
- `PLATFORM_OWNER`, `PLATFORM_LEGAL_EDITOR` or `PLATFORM_LEGAL_PUBLISHER`: `GET /platform/legal/documents`, `GET /platform/legal/versions/{id}` (includes drafts).
- `PLATFORM_OWNER` or `PLATFORM_LEGAL_EDITOR`: `POST /platform/legal/documents/{code}/versions` (draft, 201), `POST /platform/legal/versions/{id}/discard`.
- `PLATFORM_OWNER` or `PLATFORM_LEGAL_PUBLISHER`: `POST /platform/legal/versions/{id}/publish` `{expected_row_version, effective_from?}`; not in the past or before the previous version; published versions are immutable (409).
- **GROUP-B-LEGAL-AND-UX-001 (11 December 2026, Product Owner decision):** an ACTIVE `PLATFORM_OWNER` (active operator, active account, completed activation, active role assignment — read from the stored records, never from a username, email or the client) holds both legal authorities itself. The delegated `PLATFORM_LEGAL_EDITOR` / `PLATFORM_LEGAL_PUBLISHER` roles are unchanged and keep their separation (an editor does not publish, a publisher does not draft). No request or response shape changed; there is still no endpoint to edit a draft in place (a revision is a new draft).
- `PLATFORM_PRIVACY`: `GET /platform/privacy-requests`, `GET /platform/privacy-requests/{id}`, `POST /platform/privacy-requests/{id}/transition` — `PLATFORM_ACCOUNT` requests only.

### 6. Role-assignment change (§15)
`POST /organizations/{org}/role-assignments` and `.../{id}/revoke` now check `role.assign` first: a member without it gets 403 whatever the role or assignment id. An authorized administrator targeting the Super Administrator role still gets 409 (use the super-admins workflow).

## Part IV — Platform operations API (backend, GROUP-C-PLATFORM-OPERATIONS-001, 11 December 2026)

Dedicated `/platform/...` reads for Platform Administration. Every route needs a session (and CSRF on writes), checks an **active** platform role from the stored records (active operator, active account, active role assignment, verified login email; otherwise `403 PLATFORM_ACTIVATION_PENDING`) and records refusals. Responses carry **platform registry metadata only**: no student, guardian, staff, attendance, academic, fee or document record, and no ORM object. Lists are bounded (`limit` ≤ 100, audit ≤ 200; `offset` ≥ 0). Invalid filters return `422 INVALID_INPUT`; unknown ids `404`; other roles `403`; no session `401`. All routes are read-only (other methods `405`).

| Route | Roles | Returns |
|---|---|---|
| `GET /platform/organizations?search&status&organization_type&onboarding&limit&offset` | `PLATFORM_OWNER` | `{items[{id, legal_name, display_name, organization_type, status, onboarding_status, created_at, updated_at, row_version, school_count}], total, limit, offset, status_counts{ACTIVE, INACTIVE}, onboarding_pending}`. Search: display/legal name, or the id when digits. Counts ignore the status filter. |
| `GET /platform/organizations/{id}` | `PLATFORM_OWNER` | The above plus `timezone`, `contact_email`, `contact_phone`, `contact_address`, `administrator_state` (`NONE` / `INVITED` / `APPOINTED`) and `schools[{id, school_code, display_name, status}]` (≤ 100). |
| `GET /platform/schools?search&status&organization_id&limit&offset` | `PLATFORM_OWNER` | `{items[{id, school_code, legal_name, display_name, status, organization_type, created_at, updated_at, row_version, organization{id, display_name, organization_type, status}}], total, limit, offset, status_counts}`. Search: names, school code, parent display name, or id. |
| `GET /platform/schools/{id}` | `PLATFORM_OWNER` | The above plus the school's contact fields. |
| `GET /platform/metrics` | `PLATFORM_OWNER` | `registered_trusts` (type `TRUST`), `standalone_school_organizations`, `registered_organizations`, `registered_schools`, `active_operators`, `pending_actions`, `pending_onboarding`, `pending_operator_activation`, `pending_actions_definition`. |
| `GET /platform/operators` | `PLATFORM_OWNER` | `{items[{user_id, first_name, last_name, username, operator_status, account_status, roles, is_owner, activation_state, created_at}], total, active, pending, inactive}`. `activation_state`: `ACTIVE`, `PENDING_CREDENTIALS`, `PENDING_EMAIL`, `INACTIVE`. No email, password, hash or token. |
| `GET /platform/audit-events?category&search&from&to&limit&offset` | `PLATFORM_OWNER`, `PLATFORM_SECURITY` | Platform-scoped audit events only (`platform_audit_event`; tenant audit stays with the institution): `{items[{id, occurred_at, action_code, category, outcome, subject_kind, subject_id, organization_id, correlation_id, actor{type, user_id, username, first_name, last_name}}], total, limit, offset}`. `category`: `AUTHENTICATION`, `OPERATORS`, `ORGANIZATIONS`, `LEGAL`, `SUPPORT`, `PRIVACY`, `ACCOUNT_SAFETY`, `OTHER`. `from` / `to`: ISO dates (`to` inclusive). |
| `GET /platform/audit-events/summary` | `PLATFORM_OWNER`, `PLATFORM_SECURITY` | `{audit_events, security_events, operator_changes}`. |
| `GET /platform/audit-events/{id}` | `PLATFORM_OWNER`, `PLATFORM_SECURITY` | One event plus `changes`, recursively redacted (password, secret, token, hash, OTP, credential, cookie and key fields, and contact values → `"[redacted]"`). |
| `GET /platform/support-grants` | `PLATFORM_OWNER` (all, `scope: "ALL"`); `PLATFORM_SUPPORT`, `PLATFORM_SECURITY` (grants naming them, `scope: "OWN"`) | `{items[{id, organization_id, organization_name, scope_type, school_id, operator_user_id, operator_username, operator_first_name, operator_last_name, reason, starts_at, expires_at, revoked_at, state, actions}], counts{SCHEDULED, ACTIVE, EXPIRED, REVOKED}, scope}`. Read-only: grants are created and revoked by the institution. No request workflow exists. |
| `PATCH /auth/me/profile` `{first_name, last_name}` | any signed-in account (CSRF) | Changes only the caller's own first and last name: NFKC, whitespace collapsed, 1–100 characters, must start with a letter; letters, combining marks, space, `'`, `’`, `.`, `-`. Returns the `/auth/me` user object. Audit `user_account.profile_name_updated`. No role, username, email, mobile or credential change. |

**Pending Actions (proposed definition, awaiting Product Owner confirmation):** organizations whose `onboarding_status` is `PENDING`, plus active platform operators (with an active role) whose sign-in credential or login-email verification is still outstanding. It never counts tenant work items.

**Organization lifecycle** is unchanged: `POST /organizations/{id}/activate|deactivate` `{expected_row_version, reason}`, owner-only, audited; the UI takes `expected_row_version` from the registry read and re-reads after `409`.

**Administrative CLI additions:** `bootstrap` and `add-operator` accept `--first-name` / `--last-name`; `set-operator-name --user-id N --first-name F --last-name L` corrects an operator's name (audit `platform.operator_name_set`, migrator identity, the same validation).

---

## Part V — Authority Alignment & School Foundation APIs (`SCHOOL-FOUNDATION-003`, `AUTHORITY-ALIGNMENT-001`, `R1`)

All endpoints below require an authenticated session (`school_erp_session`), and all mutating `POST`/`PATCH` routes require `X-CSRF-Token`. [`web/tests/contract/openapi.json`](../web/tests/contract/openapi.json) is not yet synchronized (Frontend excluded until the consolidated School Foundation UI pass).

### 1. Workspace Discovery & Context Selection (`AUTHORITY-ALIGNMENT-001` + `R1` + `IAR-001`)
- `GET /auth/workspaces` → `{workspaces[{organization_id, organization_name, organization_type, workspace_type ("TRUST"|"SCHOOL"), school_id?, school_name?, school_code?, permissions[]}], recommended_entry ("EMPTY"|"DIRECT_SCHOOL"|"SCHOOL_PICKER"|"TRUST"|"CHOICE"|"PLATFORM")}`. Inactive `PlatformOperator` accounts do not receive `recommended_entry = "PLATFORM"`.
- `POST /auth/workspaces/select` `{organization_id, scope_type ("TENANT"|"SCHOOL"), school_id?}` → `200 {context_token, organization_id, scope_type, school_id?, expires_at, permissions[]}` (persisted in `workspace_context`, max `32` active contexts per session, bound to `(user_id, session_id)` via `fk_workspace_context_user_session`, revoked on logout, `revoke_session`, `revoke_all_user_sessions`, and cleaned up by `expire_authentication_artifacts`).
- **Context Header (`X-Workspace-Context`):**
  - Multi-school users (`>= 2` active `SCHOOL` scopes) **and** `CHOICE` users (`>= 1` active `SCHOOL` scope alongside `>= 1` active `TENANT` scope) MUST supply `X-Workspace-Context` on organization/school endpoints (including `/approvals*` and `/support-grants*`); omitting it returns `403 WORKSPACE_CONTEXT_REQUIRED`. Single-workspace no-header compatibility remains temporarily only for single-scope users until Claude Code's consolidated Frontend pass removes it.
  - A `TENANT` workspace context sets `AuthContext.tenant_only = True` (clearing `school_ids` so Trust administrative permissions never grant implicit School-operational data access).
  - A `SCHOOL` workspace context constrains `Access` to `school_id` (`tenant` permissions cleared, inheriting only `SCHOOL_APPLICABLE` `TENANT` permissions for `school_id`), preventing School A from accessing School B or Trust-only mutations (`403` / `404`). Invalid/revoked/expired tokens never fall back to broader authority (`403 WORKSPACE_CONTEXT_INVALID`).

- **Frontend handling (`FE-WORKSPACE-001`, 17 December 2026):** after sign-in an institutional (non-operator) user calls `GET /auth/workspaces`. One workspace is entered at once through `POST /auth/workspaces/select`; several are shown in a picker (Trust and School, grouped by institution) and nothing is selected until the person chooses. The returned `context_token` is held **in memory only** by `web/src/lib/api/client.ts` and is sent as `X-Workspace-Context` on every `/organizations/{id}/...` request for the active organization; a request with no matching context is **not dispatched** (`WORKSPACE_CONTEXT_REQUIRED` locally), and an answer that arrives after the workspace changed is discarded (`WORKSPACE_CHANGED`). `/auth/*`, `/platform/*`, `/invitations/*` and Platform Operators never carry it. A server `WORKSPACE_CONTEXT_REQUIRED`/`WORKSPACE_CONTEXT_INVALID` triggers one fresh selection (from the address, or the single workspace) and, if it repeats, the picker. Nothing about the workspace is written to browser storage, so a refresh re-enters from the address (`/trusts/{org}[/schools/{school}]`) or the single workspace, and otherwise asks again. Navigation, dashboard and `useAccess` use the workspace's server-reported `permissions`; Trust authority is never read from School access. Backend compatibility behaviour for single-scope users is unchanged.

### 2. School CRUD & Timezone (`SCH-019`)
- `GET /organizations/{id}/schools`, `POST /organizations/{id}/schools` (`{school_code, legal_name, display_name, timezone?}`), `GET /organizations/{id}/schools/{school_id}`, `PATCH /organizations/{id}/schools/{school_id}` (`{expected_row_version, school_code?, legal_name?, display_name?, status?, timezone?}`).
- `timezone` is a nullable IANA identifier (e.g., `Asia/Kolkata`, `Asia/Dubai`, `America/New_York`; `None` clears the override and inherits `organization.timezone`). Historical timestamps and stored calendar dates are never rewritten when changing `timezone`.

### 3. Campus CRUD & Shared-Campus Delegation (`SCH-007`, `AA-02`)
- `GET/POST /organizations/{id}/campuses`, `GET/PATCH /organizations/{id}/campuses/{campus_id}` (`{expected_row_version, campus_code?, name?, address_json?, status?}`).
- `GET/POST /organizations/{id}/schools/{school_id}/campuses` (atomic Campus creation + immediate `SchoolCampusAssignment` for `school_id`), `GET /organizations/{id}/schools/{school_id}/campuses/{campus_id}`.
- **Authorization:** Principals with `campus.manage` may create Campuses and update/deactivate Campuses used exclusively by their authorized School. Shared Campuses (actively/future assigned to `> 1` School) require either Organization-wide `campus.manage_shared` (`TENANT`) or an active resource-specific `CampusAdministrator` delegation on that `campus_id`.
- **Frontend handling (`SCH-FE-007`):** the Trust register uses list, create, get and patch; Campus detail also reads `GET /campus-assignments?campus_id=` (read-only). Lifecycle is `ACTIVE`/`INACTIVE` only. Management controls follow the permissions held; every refusal (`403`, `409` duplicate code or stale `expected_row_version`) is the server's. Address is a free-form object edited as `line1`, `line2`, `city`, `state`, `postal_code`, `country`.
- **Frontend handling (`SCH-FE-002-004-019`):** the Frontend always sends `timezone: "Asia/Kolkata"` where a registration call requires one and never offers a choice; `POST /schools` has no timezone field (the School inherits). School lifecycle sends `{target_status, reason, expected_row_version}`; `effective_timezone` is displayed as returned and never relabelled as IST; `working-day-resolution` is read-only. (Server policy: see `SCH-POLICY-001` below.)
- **Policy (`SCH-POLICY-001`, `DEC-IST-001`):** newly set zones must be `Asia/Kolkata` on `POST /organizations`, `POST /organizations/standalone-school`, `PATCH /organizations/{id}` and `PATCH …/schools/{school_id}` (422 `INVALID_INPUT` otherwise); `POST …/schools` returns 409 when the organization's zone is not IST. Stored non-IST values are unchanged.
- **Policy (`DEC-SCH-001`):** `POST …/schools/{school_id}/lifecycle`, and `status` on `PATCH …/schools/{school_id}`, require organization-wide `school.administer` (403 for School-scoped authority).
- **Frontend handling (`SCH-FE-008-009-016`):** assignments are listed with `status` and `timeframe` filters (`CURRENT`, `FUTURE`, `HISTORICAL`, and `status=CANCELLED`); end sends `{ends_on, expected_row_version}`, cancel `{expected_row_version}`; no reason is sent because the API has none. `GET /campus-assignments/{assignment_id}` is intentionally unused.
- `GET /organizations/{id}/campuses/{campus_id}/administrators` → `{items[{id, organization_id, campus_id, membership_id, status, revoked_at?, created_at, updated_at, row_version}], total}` (requires `campus.manage` or `campus.manage_shared`; `campus.view` alone is `403`).
- `POST /organizations/{id}/campuses/{campus_id}/administrators` `{membership_id}` → `201` (requires durable `campus.manage` or `campus.manage_shared` at `TENANT` scope; self-grant refused with `403 SELF_ASSIGNMENT`).
- `POST /organizations/{id}/campuses/{campus_id}/administrators/{admin_id}/revoke` `{expected_row_version}` → `200`.

### 4. School–Campus Assignments & Historical Lifecycle (`SCH-008`, `SCH-009`, `SCH-016`)
- `GET /organizations/{id}/campus-assignments?school_id&campus_id&timeframe&as_of&include_cancelled&limit&offset` (`timeframe`: `CURRENT|FUTURE|HISTORICAL|ALL`), `GET /organizations/{id}/campus-assignments/{assignment_id}`.
- `GET/POST /organizations/{id}/schools/{school_id}/campus-assignments` (`{campus_id, starts_on, ends_on?}` — half-open `[starts_on, ends_on)` period, School-row locked against overlaps).
- `POST /organizations/{id}/schools/{school_id}/campus-assignments/{assignment_id}/end` `{ends_on, expected_row_version}` (preserves historical period).
- `POST /organizations/{id}/schools/{school_id}/campus-assignments/{assignment_id}/cancel` `{expected_row_version, reason}` (marks `CANCELLED` with audit trail).
- **Authorization:** Principals with `campus_assignment.manage` at `SCHOOL` scope may create, end, and cancel assignments for their own authorized School only.

### 5. School-Owned Roles, Governing Principals & School Staff Removal (`AA-03`)
- `GET/POST /organizations/{id}/roles` (supports `scope_type: "TENANT"|"SCHOOL"` and `school_id`; School-owned roles can only be assigned at that `school_id`).
- A successful `POST` to `roles`, `roles/{id}/copy` or `role-templates/{code}/copy` returns the saved role without requiring `role.view`; `GET` on roles still requires it (`DEC-RBAC-CLOSURE-002`).
- `school_principal.manage` (`RESERVED_GOVERNANCE`) is **strictly non-delegable** in custom roles (`403` on `create_role` / `set_role_permissions`).
- `GET /organizations/{id}/schools/{school_id}/governing-principals`, `POST /organizations/{id}/schools/{school_id}/governing-principals` `{membership_id, role_id, starts_on?, ends_on?}`, `POST /organizations/{id}/schools/{school_id}/governing-principals/{assignment_id}/revoke` `{expected_row_version}`.
- `POST /organizations/{id}/schools/{school_id}/members/{membership_id}/remove` `{}` (no required body fields; revokes only that School's non-governing assignments without suspending organization-wide membership; refuses removing governing Principals without `school_principal.manage`).

### 6. Configurable Academic Foundation (`SCHOOL-FOUNDATION-004` — `SCH-010`, `SCH-011`, `SCH-012`, `SCH-017`, `SCH-018`)
All routes are under `/organizations/{organization_id}/schools/{school_id}`, require an authenticated session + CSRF + active School `WorkspaceContext` (when ambiguous), and enforce School-scoped `academic.view`, `academic.manage`, or `academic_calendar.manage`:
- **Boards & Starter Templates (`SCH-010`):**
  - `GET /academic-boards` (`academic.view`) → `{items[{id, board_code, name, short_name, description, is_system, status, templates[]}]}`
  - `GET /academic-templates/{template_id}/versions` (`academic.view`) → `{items[{id, template_id, version_number, version_label, structure_json, disclaimer, status, ...}]}`
  - `POST /academic-configs/from-template` (`academic.manage`) `{template_version_id, config_code, name, effective_from, effective_to?, activate?}` → `201 SchoolAcademicConfigOut` (atomically clones levels, departments, streams, classes, sections for that School only).
- **Versioned School Academic Configs & History (`SCH-010`, `SCH-018`):**
  - `GET /academic-configs?status&as_of&limit&offset` (`academic.view`), `POST /academic-configs` (`academic.manage`, supports `source_config_id` cloning), `GET /academic-configs/{config_id}?as_of` (`academic.view`, returns `{config, levels, streams, classes, sections}`), `PATCH /academic-configs/{config_id}` (`academic.manage`, `expected_row_version`), `POST /academic-configs/{config_id}/activate` (`academic.manage`), `POST /academic-configs/{config_id}/archive` (`academic.manage`).
- **Academic Years, Terms & Calendars (`SCH-011`):**
  - `GET /academic-years?status&as_of&limit&offset` (`academic.view`), `POST /academic-years` (`academic_calendar.manage`), `GET /academic-years/{year_id}` (`academic.view` — includes `effective_timezone`, `timezone_inherited`), `PATCH /academic-years/{year_id}` (`academic_calendar.manage`), `POST /academic-years/{year_id}/lifecycle` (`academic_calendar.manage`, `action: ACTIVATE|CLOSE|ARCHIVE`).
  - `GET/POST /academic-years/{year_id}/terms`, `PATCH /academic-years/{year_id}/terms/{term_id}` (validated within academic year bounds).
  - `GET/POST /academic-years/{year_id}/calendar-entries`, `PATCH /academic-years/{year_id}/calendar-entries/{entry_id}` (`entry_type: HOLIDAY|VACATION|ACADEMIC_EVENT|TERM_BOUNDARY|WORKING_DAY_EXCEPTION|OTHER`).
  - Overlap (`SCH-POLICY-002`): create, amend, activate and rollover answer `409 CONFLICT` with a readable message. Years that are or have been in effect never share a date in a School; other years share dates only across different academic configurations. Rollover preview reports `DESTINATION_YEAR_OVERLAP`.
- **Departments & Configurable Hierarchy (`SCH-012`, `SCH-017`):**
  - `GET/POST /academic-departments`, `PATCH /academic-departments/{department_id}` (School-scoped, independent of class hierarchy).
  - `GET/POST /academic-configs/{config_id}/streams`, `PATCH /academic-configs/{config_id}/streams/{stream_id}` (`AcademicStreamOut` includes `department_name_snapshot` for historical preservation).
  - `GET/POST /academic-configs/{config_id}/levels?as_of`, `PATCH /academic-configs/{config_id}/levels/{level_id}` (cycle-checked parent chain).
  - `GET/POST /academic-configs/{config_id}/classes?as_of`, `PATCH /academic-configs/{config_id}/classes/{class_id}` (`AcademicClassOut` includes `department_name_snapshot` for historical preservation).
  - `GET/POST /academic-configs/{config_id}/sections?class_id&as_of`, `PATCH /academic-configs/{config_id}/sections/{section_id}`.

### 7. Deferred Frontend Integration Backlog (`F-08` — Claude Code Consolidated Frontend Pass)
**Delivered by `FE-WORKSPACE-001` (17 December 2026):** workspace discovery after sign-in; `DIRECT_SCHOOL`, `SCHOOL_PICKER`, `TRUST`, `CHOICE`, `PLATFORM` and `EMPTY` handling; in-memory `X-Workspace-Context` handling; context-aware API requests; workspace-scoped permissions in navigation; stale-response rejection; Switch-workspace UI; workspace identity in the application bar. `web/tests/contract/openapi.json` was regenerated by `FE-PREP-001`; the remaining uncovered operations are tracked in `web/tests/contract/uncovered-operations.json` (252 at `FE-PREP-001`, 250 after `FE-WORKSPACE-001`, 241 after `TRUST-FE-015`, 227 after `TRUST-FE-016`, 217 after `TRUST-FE-017`).

Pending Frontend work (not implemented in Backend-only passes): Campus management UI; School-owned role administration; Governing Principal administration; School staff administration; School timezone settings UI; Academic Foundation & Progression UI; Policy, School Settings & Approval Policy Rule UI; School lifecycle UI; and Approval & Support-Grant workspace integration.

---

## Part VI — School Foundation Completion APIs (`SCHOOL-FOUNDATION-005`, candidate `0029`)

### School Lifecycle (`SCH-004`)
- `POST /api/v1/organizations/{organization_id}/schools/{school_id}/lifecycle` — explicit `ACTIVE` / `INACTIVE` transition (organization-wide `school.administer`, `DEC-SCH-001`; `reason`, `expected_row_version`, records `school.deactivated` / `school.reactivated` audit events).

### Academic Progression & Promotion Rules (`SCH-013`)
- `GET /api/v1/organizations/{organization_id}/schools/{school_id}/academic-progression-rules` (`academic.view`)
- `POST /api/v1/organizations/{organization_id}/schools/{school_id}/academic-progression-rules` (`academic_progression.manage`, `PROMOTE` / `GRADUATE` / `RETAIN` / `ALTERNATIVE_PATHWAY`)
- `POST /api/v1/organizations/{organization_id}/schools/{school_id}/academic-progression-rules/{rule_id}/activate` (`academic_progression.manage`)
- `POST /api/v1/organizations/{organization_id}/schools/{school_id}/academic-progression-rules/{rule_id}/retire` (`academic_progression.manage`)
- `GET /api/v1/organizations/{organization_id}/schools/{school_id}/academic-progression-rules/preview` (`academic.view`, read-only `as_of` pathway resolution)
- Integrity (`SCH-FE-013-R1`): creation and activation return `409` for an identical overlapping rule; activation returns `409` for a circular chain; a stream on a class without streams, or a destination stream on `GRADUATE`, returns `422` at creation (`409` for an older draft at activation).
- `SCH-FE-013-R2`: cycle detection treats an unspecified destination stream as able to reach any stream of the destination class. `PATCH .../academic-configs/{config_id}/classes/{class_id}` returns `409` when `allows_streams` would be turned off while draft, current or future rules use the class's streams; the message names up to three.

### Typed Institutional Policies, School Settings & Approval Policy Rules (`SCH-020`, `SCH-014`)
- `GET /api/v1/organizations/{organization_id}/policy-definitions` (`policy.view`)
- `GET /api/v1/organizations/{organization_id}/policies`, `POST .../policies`, `PATCH .../policies/{version_id}`, `POST .../policies/{version_id}/activate`, `POST .../policies/{version_id}/retire`, `GET .../policies/resolve` (`policy.view` / `policy.manage`, 6-tier precedence)
- `GET /api/v1/organizations/{organization_id}/school-settings`, `POST .../school-settings`, `POST .../school-settings/{setting_id}/retire`, `GET .../school-settings/resolve` (`policy.view` / `policy.manage`)
- `GET /api/v1/organizations/{organization_id}/approval-policy-rules`, `POST .../approval-policy-rules`, `POST .../approval-policy-rules/{rule_id}/activate`, `POST .../approval-policy-rules/{rule_id}/retire` (`policy.view` / `approval_policy.manage`)
  - **`0036` candidate (`SCH-014`, decision `004-D-04`).** Create accepts `is_mandatory` (default `false`; **Trust (`TENANT`) rules only**, otherwise `422`); responses carry `is_mandatory`. The designation is set at creation and cannot be edited. A mandatory Trust rule governs over every School rule with the same `rule_code`: a School rule that overlaps an active mandatory rule is refused at creation and activation (`409`), and one activated before the mandatory rule is displaced, not changed, while it is in force. Precedence, strongest first: mandatory Trust rule, School rule, ordinary Trust rule; then later `effective_from`, then higher id. A School administrator cannot create, activate or retire Trust rules (`403`).
  - `GET .../approval-policy-rules/resolve?rule_code=&target_kind=&action_code=&school_id=&as_of=` (`policy.view`; School workspaces see only their own School): read-only preview returning `governing_tier`, `governing_rule` and every `considered` rule, strongest first. `as_of` defaults to the School's local date.
  - **`SCH-014` delegated journey (24 December 2026).**
    - The School Principal template (version 2) holds `approval_policy.manage` for its own School. Migration `0051` (candidate) adds it to roles copied from the template; a role assigned Trust-wide is left unchanged.
    - `GET .../approvals` and `.../approvals/{id}` return `may_decide`. `.../approvals/{id}` returns `capacity_plan` `{id, status, row_version, may_approve, may_reject}` for a capacity plan request, so a delegate needs no academic read access. `GET S/capacity-plans` returns `may_approve` and `may_reject`. All are `null` where not calculated, and are hints: every decision is checked again.
    - Deciding a capacity request and finalizing the plan remain two steps: `POST .../approvals/{id}/approve`, then `POST S/capacity-plans/{plan_id}/approve`. `reject` on the plan is one step and is refused to the requester (`403 SELF_APPROVAL_FORBIDDEN`).
    - A delegated decide, finalize or plan `reject` rechecks that the request's rule still governs, and is ordered against retirement of that rule (`409`). Recovery: reload the request; `may_approve` and `may_reject` say what is still possible. An approval that expired before finalizing cannot be finalized or cancelled: another approver rejects the plan, and it is planned again.
    - A delegation of a School rule must be `SCHOOL` scope at that School (`409`), and an ended rule cannot be delegated (`409`). It reports `INEFFECTIVE` / `APPROVAL_RULE_UNAVAILABLE` while its rule is retired, not yet in force, ended, or always displaced by a stronger rule. Displacement by a threshold rule depends on the plan and is refused per request.
    - `GET .../approval-delegations?school_id=` also returns unrevoked Trust-wide delegations of Trust rules that are scheduled or active at that School.
    - A School's own rule treats its `approve_permission` as governed for general and acting delegation at that School only (Trust-wide delegation still considers every rule).
    - `GET .../members` items carry `first_name` and `last_name` (nullable).
  - Approval requests (`ApprovalRequestOut`) carry `policy_rule_id`, the configured rule that governed the request when it was made (`null` for requests made before `0036` or under a registered server policy). A request keeps the permission and rule it was made with; later configuration never re-decides it.

---

## Part VII — Expanded School Foundation APIs (`SCH-021`–`SCH-035`, `0029`–`0035`)

**Status:** implemented, verified on disposable databases, activated on `school_erp_dev`, **not accepted, not production ready.** This is a route inventory, not a field-level contract; request and response schemas come from the live OpenAPI schema. All paths are under `/api/v1`. **S** = `/organizations/{organization_id}/schools/{school_id}`.

### Regulatory profile, affiliations and committees (`SCH-021`, `022`, `028`)
Permissions: `school_regulatory.view` / `manage` / `verify`, `committee.view` / `manage`.
- `GET`, `PUT` `S/regulatory-profile`; `POST` its `verify`
- `GET`, `POST` `S/regulatory-identifiers`; per record `verify`, `retire`
- `GET`, `POST` `S/affiliations`; per record `activate`, `renew`, `verify`, `retire`
- `GET`, `POST` `S/committees`, `PATCH` a committee; `GET`, `POST` `S/committee-people`
- `GET`, `POST` `S/committees/{body_id}/appointments`; `POST` `.../end`
- Frontend notes (`SCH-FE-028-030`): `GET` `S/committee-people` omits contact details and notes unless the caller holds `committee.manage`; an appointment has no edit, cancel or document-removal operation; `supporting_doc_ref` is refused; `INSTITUTIONAL_MEMBER` requires `membership_id` of a member with a role in the School.

**Frontend consumption (`SCH-FE-021-022-029`, 19 December 2026).** The `22` regulatory profile, identifier, affiliation, affiliation evidence and School document operations are used by the School Compliance screens. Contract limits: no operation removes an evidence link, corrects document metadata, configures document requirements or delivers reminders; School documents have no options read, so categories and upload rules (PDF, PNG, JPEG or plain text, `5 MiB`) are repeated in `web/src/lib/api/school-documents.ts` and must change with the Backend; identifier values are returned unmasked.

**`SCH-FE-021-022-029-R1` (19 December 2026; `0043` activated the same day by `MIG-SCH-0043-001`).** Supersedes the contract limits above except reminder delivery. All under `/api/v1/organizations/{organization_id}`; `S` is `/schools/{school_id}`. Writes need `X-CSRF-Token`.

| Operation | Permission | Notes |
|---|---|---|
| `PATCH S/documents/{id}` | `document.manage` | `expected_row_version`, `change_reason` and only the changed fields; `null` clears an optional one. No-op writes nothing. Retired: `409`. |
| `GET S/documents/responsible-officers` | `document.manage` | Eligible members as `membership_id`, `display_name`. |
| `GET S/affiliations/{aid}/documents?include_removed=true` | as before | Removed links carry `removed_at`, `removed_by_user_id`, `removal_reason`. |
| `POST S/affiliations/{aid}/documents/{link_id}/remove` | `school_regulatory.manage` and `document.view` | `reason`. Repeat, retired or renewed affiliation: `409`. |
| `GET`, `POST document-requirements` (Trust) and `S/document-requirements` | `document.view`; write `document_requirement.manage` | A new definition is a draft. |
| `POST …/document-requirements/{id}/supersede`, `/activate`, `/retire` | `document_requirement.manage` | Activation ends the superseded definition the day before. |
| `GET S/document-compliance` | `document.view` | Per applicable requirement: `SATISFIED`, `ATTENTION_REQUIRED`, `UNVERIFIED`, `EXPIRED`, `MISSING` or `NOT_APPLICABLE`, with its evidence. The contract `SCH-033` may reuse. |
| `GET`, `POST S/document-requirements/{id}/evidence` | `document.view`; write `document.manage` | Explicit association of an active School document of the same category. `GET` includes removed links. |
| `POST S/document-requirement-evidence/{link_id}/remove` | `document.manage` | `reason`. |

Changed responses: documents add `responsible_officer_name`; identifiers add `value_masked` and mask sensitive values; `document_version_id` of a link may be `null` (the current version). Attaching the same document version to an affiliation twice is now `409`.

**`SCH-FE-021-022-029-R2` (19 December 2026, same candidate `0043`).** No new operations; published total stays `579`.

- Identifier creation (School and Trust) accepts optional `sensitivity` (`PUBLIC` or `SENSITIVE`) for `OTHER_INSTITUTIONAL` only; anything else is `422`. Unclassified is sensitive. Responses add `sensitivity`. It is set when the identifier is recorded; to change it, retire and record again.
- Document link reads add `document_title` and `removed_by_name`, filled only for a caller holding `document.view`.
- Concurrent identical affiliation evidence or Trust document links: one `201`, the other `409`.
- Trust document amendment and renewal reset institutional verification on a material change, as School correction does. Trust documents still have **no verification operation**.
- Requirement evidence: a rejected current version never satisfies; where scanning is enforced, an unscanned one does not either. Dates are judged on the India calendar date; a document is valid through its expiry date.

**`SCH-FE-021-022-029-R3` (19 December 2026).** No new operations. Attaching the same document version to one committee appointment twice is `409`. Linking requirement evidence now applies the same scan gate as other links: where scanning is enforced (production, staging) only `CLEAN` content is accepted.

### Documents, branding and numbering (`SCH-029`, `030`, `031`)
Permissions: `document.view` / `manage` / `verify` / `download`, `branding.view` / `manage`, `numbering.view` / `manage`.
- `GET`, `POST` `S/documents`, `GET` one; `POST` `versions`, `verify`, `retire`; `GET` `download`
- `GET`, `POST` documents linked to `S/affiliations/{id}` and `S/committees/{body_id}/appointments/{id}`
- `GET`, `POST` `S/branding-profiles`; `activate`, `retire`
- Frontend notes (`SCH-FE-028-030`): a School branding profile has no update or delete; effective values come from `GET S/branding/effective`; activation over an overlapping version is refused unless `replace_active` is set and the new start is not in the past; a version that has taken effect cannot be retired; a logo must be an `ACTIVE` `BRAND_LOGO` document of the same School with a PNG or JPEG version that passes the scan gate (`422`).
- Frontend notes (`SCH-FE-025-035-026`): facility, building and floor codes are fixed once recorded; `facility_type` is a free capital-letter code; association and capacity-plan dates differ (`effective_to` exclusive for associations, inclusive for plans); capacity submit, approve and reject are called by the Frontend since the `BG-1` correction (`RISK-SF-012`): rule choice is by workflow through the shared resolver, a request records `policy_rule_id`, and its `payload_json` carries the plan in words (School, year, configuration, class, stream, section, Campus, period, proposed and previous approved seats).
- `GET`, `POST` `S/numbering-schemes`; `activate`, `retire`; `GET` `preview`

### Extended academic configuration (`SCH-023`, `024`, `027`)

Frontend use (`SCH-027`, 20 December 2026): all twelve `working-patterns` and `shifts` operations and `working-day-resolution` (with `campus_id`) are called from the Working patterns and Shifts tabs of Academic setup. Pattern writes need `academic_calendar.manage`, shift writes `academic.manage`, historical records also `school.administer`. `effective_to` is exclusive. No contract change.

Campus applicability (`SCH-FE-027-R1`, `DEC-SCH-027`): a Campus pattern resolves only inside the School–Campus assignment it was set up under. Activating or re-targeting a draft written before that assignment was recorded answers `409`. The overlap check on activation compares Campus patterns of the same assignment only. `GET working-patterns` adds, per item: `assignment_state` (`CURRENT`, `UPCOMING`, `ENDED`, `NONE`; `null` for School-wide), `assignment_ends_on` (exclusive or `null`) and `superseded_by_reassignment`. These three are derived for the list; other pattern responses return their defaults. No operation added or removed.

Campus shifts (`SCH-FE-027-R2`) follow the same rule in resolution, activation (`409` for a draft of an earlier assignment), update and the overlap check between revisions of one code. `GET shifts` returns the same derived fields, and both lists also return `assignment_id` (the assignment a Campus record belongs to; `null` otherwise). Year rollover reports `EARLIER_CAMPUS_ASSIGNMENT` in `skipped_associations` for a year-specific Campus pattern left from an earlier assignment, and does not count such shifts in `reusable_active_shifts`. No operation added or removed.
Permissions: `academic.view` / `manage`, `academic_calendar.manage`.
- `S/teaching-mediums` (`GET`, `POST`, `PATCH`); `S/academic-configs/{config_id}/medium-assignments` (`GET`, `POST`, `retire`); `GET` `.../effective-mediums`
- `S/subjects` (`GET`, `POST`, `PATCH`); under a configuration, `curriculum-offerings` and `subject-groups` (`GET`, `POST`, `PATCH`, `retire`; group `items` add and retire)
- `S/working-patterns` and `S/shifts` (`GET`, `POST`, `PATCH`, `activate`, `retire`); `GET` `S/working-day-resolution`
  - **`0036` candidate (`SCH-027`).** Create accepts `historical` and `historical_reason` on patterns and shifts: a record of past configuration made at onboarding. It needs `school.administer` in addition to the normal permission, a reason, and an `effective_to` no later than today (School-local) and no later than the first prospective record of its kind, so it can only fill dates that were resolved from defaults. Activating it sets status `RETIRED` (it has ended; the database refuses an `ACTIVE` historical record). Responses carry `is_historical` and `historical_reason`; `working-day-resolution` returns `from_historical_record`.
  - `POST S/working-patterns/{id}/void-historical` and `POST S/shifts/{id}/void-historical` (`expected_row_version`, `change_reason`; `school.administer`): withdraws a recorded historical record (kept, status `CANCELLED`, audited with its previous values) so a corrected one can be recorded under the same code. Operational records are not corrected this way; retire them. Recorded history cannot be retired.
  - `PATCH` accepts `clear_effective_to`, `clear_campus` (and `clear_academic_year` for patterns) on a draft. `retire` on a record already retired with a future end date shortens that end (never extends it, never before today). Calendar entries of a `DRAFT` academic year do not affect resolution until the year is activated; naming the year in `working-day-resolution` previews it. `calendar_settings_json` rejects reserved schedule keys at any depth, in any case or spacing.

### Facilities, associations and capacity (`SCH-025`, `035`, `026`)
- Under `/organizations/{organization_id}/campuses/{campus_id}`: `buildings` (`GET`, `POST`, `PATCH`), `buildings/{building_id}/floors` (`GET`, `POST`, `PATCH`), `facilities` (`GET`, `POST`, `PATCH`); Campus authority applies
- `S/academic-configs/{config_id}/campus-associations` and `facility-associations` (`GET`, `POST`, `PATCH`, `retire`, `end`)
- `GET`, `POST` `S/capacity-plans`, `PATCH`; `submit`, `approve` (`academic_capacity.approve`), `reject`, `revise`, `retire`; `GET` `S/capacity-resolution`

### Rollover, bulk data and readiness (`SCH-032`, `034`, `033`)
- `POST` `S/academic-rollovers/preview`, `POST` `S/academic-rollovers`, `GET` `.../{run_id}`
- `GET` `S/bulk-master-data/entities` and `/templates/{entity_type}`; `POST` `.../import/preview`, `.../import/execute`; `GET` `.../imports/{batch_id}`, `.../export/{entity_type}`
- `GET` `S/readiness` (derived, never editable)

### Behaviour changes since Part VI (Frontend must allow for these)
| Area | Behaviour |
|---|---|
| Numbering | New `POST S/numbering-schemes/{scheme_id}/retire` (`expected_row_version`, optional `effective_to`); past end `422`; stale or already retired `409` |
| Capacity resolution | Adds `broader_approved_constraints` |
| Rollover preview | Warnings `RETIRED_MASTERS_NOT_COPIED`, `CALENDAR_TIMEZONE_CARRIED_FROM_SOURCE_YEAR`; counts exclude skipped records |
| Affiliations | `effective_status` can be derived `RENEWED`, once the successor starts |
| Effective dates | Activating settings or policies with a past `effective_from` is `422`; activating a pattern or shift after its start, or for a closed or archived year, is `409` |
| Conflicts (`409`) | Rewriting the past of a Campus assignment; swapping a year's configuration under capacity plans; retiring a setting or branding profile that has a later replacement |
| Facilities | Retirement allowed once its associations have ended |
| Bulk data | Canonical export file name; errors do not echo input; department codes returned as stored (normalized, not upper-cased) |
| Boundaries (`SCH-015`) | Catalogue and template routes need School read access; document-link lists return `404` for a parent outside the School |
| Authorization clock | `409 TIME_UNVERIFIED` when a write or protective check needs a verified time; time-limited assignments are not honoured until one exists; health reports `degraded` |

## Part VIII — Trust Foundation APIs (`TRUST-015`, candidate `0037`)

Base `O` = `/api/v1/organizations/{organization_id}/legal-entity`. Trust-level only: a School workspace is refused (`403`). Permissions are the new, non-School `trust_legal.view`, `trust_legal.manage` and `trust_legal.verify` (held by the Trust Super Administrator; nothing implies another, and `organization.*` or `school_regulatory.*` grants nothing here).

### Legal entity profile (append-only revisions)
| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET` | `O` | view | Current revision (or `null`), `revision_count`, derived `registration_state` (a `REGISTERED` entity past `registration_valid_until` reads `EXPIRED`) |
| `GET` | `O/entity-types` | view | Entity types (informational `registration_expected`, `suggested_identifier_types`), registration statuses, amendment kinds. Nothing is ever required by type |
| `GET` | `O/revisions` | view | Full history, newest first |
| `POST` | `O/revisions` | manage | First statement (`amendment_kind=INITIAL`, no `expected_revision_no`) or an amendment (`expected_revision_no` of the current revision). Fields left out carry over; `null` clears. Returns `201` |
| `POST` | `O/verify` | verify | `expected_row_version`, `verification_status`, `verification_notes`; verifies the current revision without changing its content |

- **Rules (`422`):** unknown `entity_type`; `OTHER` needs `entity_type_other` (and only `OTHER` may carry it); `REGISTERED` needs `registration_number` and `registering_authority`; `NOT_REQUIRED` carries no number or date; `registration_date` not in the future; `registration_valid_until` not before it; two-letter `office_country_code`; control characters; an amendment that changes nothing, or none of the fields of its `amendment_kind`; `effective_from` in the future or before the revision it amends; a second `INITIAL`, or a first revision that is not `INITIAL`.
- **Conflicts (`409`):** stale or missing `expected_revision_no`; concurrent first statements (exactly one wins); stale `expected_row_version`.
- **History:** a superseded revision keeps its recorded content, reason and amendment reference; its `effective_to` is the successor's `effective_from`. `organization.legal_name` remains the single live name and follows the current revision. Once a profile exists, `PATCH /organizations/{id}` with a changed `legal_name` is `409` (amend the profile instead); other organization fields are unaffected. The correspondence address remains `organization.contact_address`.
- **Audit:** `organization_legal_profile.recorded` / `.verified`: revision number, kind, changed field names and (for names) from and to; never identifier values.

- **Frontend handling (`TRUST-FE-015`, 17 December 2026):** all nine operations in this group have a client (`web/src/lib/api/legal-entity.ts`). The UI sends `expected_revision_no` and only changed fields for an amendment, caps `effective_from` at today in the Trust's time zone, and reloads the Trust after a change so `organization.legal_name` stays the single source. There is no representative operation in this group; representatives are `TRUST-016` appointments (`is_authorized_representative`).

### Statutory identifiers (Trust scope of `institutional_identifier`)
| Method | Path | Permission |
|---|---|---|
| `GET`, `POST` | `O/identifiers` | view; manage |
| `POST` | `O/identifiers/{identifier_id}/verify` | verify |
| `POST` | `O/identifiers/{identifier_id}/retire` | manage |

- Types: `TAX_PAN`, `TAX_TAN`, `TAX_GSTIN` (format-checked, normalised to upper case without spaces), `TAX_80G`, `TAX_12A`, `FCRA_REG_NO`, `CSR1_REG_NO`, `OTHER_INSTITUTIONAL`. `TRUST_REG_NO` is refused at Trust scope (`422`): the registration number lives only in the profile.
- **Sensitive values:** PAN, TAN and GSTIN are returned masked (last four characters, `value_masked: true`) to callers who hold only `trust_legal.view`; callers who manage or verify see the full value. List and detail responses carry `effective_status`.
- The School-scope identifier routes and their `school_regulatory.*` permissions are unchanged.

### Trust document register (`TRUST-017`, candidate `0039`)

Base `T` = `/api/v1/organizations/{organization_id}/trust-documents`. Trust-level only (a School workspace is refused with `403`). Permissions: non-School `trust_document.view`, `trust_document.manage` and `trust_document.download` (Trust Super Administrator). `document.*` grants nothing here. `view` never returns file content.

| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET` | `T/options` | view | Categories, validity states, link kinds and roles, allowed media types, maximum upload size |
| `GET` | `T` | view | Paginated (`limit` 1–100, `offset`; `total`). Filters: `category`, `status` (`ACTIVE` default, `RETIRED`, `ALL`), `validity` (`VALID`, `UPCOMING_RENEWAL`, `RENEWAL_DUE`, `EXPIRED`, `NO_EXPIRY`), `attention`, `expiring_within_days`, `expiry_from/to`, `renewal_due_from/to`, `q` (title or reference, wildcards literal), `has_file`, `legal_profile_id`, `body_id`, `person_id`, `appointment_id` |
| `POST` | `T` | manage | Record without a file: `category` (nine Trust categories; `CUSTOM` needs `category_label`), `title`, optional reference, issuing authority, issue, effective, expiry and renewal-due dates, `renewal_reminder_days`, `responsible_membership_id`. `422` when expiry precedes issue or effective date |
| `GET` | `T/{id}` | view | Document with `renewal_state`, versions (no storage key), links and validity history |
| `PATCH` | `T/{id}` | manage | `expected_row_version`; a change to the reference or a validity date needs `change_reason` and is kept as a `CORRECTION` entry. A retired document is closed (`409`) |
| `POST` | `T/{id}/versions` | manage | Multipart `file`, `expected_row_version`, `change_reason`. First upload makes version 1; later uploads replace the current version and keep the earlier ones. Invalid, mismatched or oversized files `422`/`413`; stale version or lost race `409` |
| `POST` | `T/{id}/renewals` | manage | Multipart: `renewed_on` (not future), `reason`, optional `renewal_reference`, new reference and dates, optional `file`. A new expiry must be later than the current one. Records a `RENEWAL` entry holding the previous details and version |
| `GET` | `T/{id}/download?version_id=` | download | Current or a chosen earlier version, also for a retired document; `404` with no file; attachment, `nosniff`, `no-store` |
| `POST` | `T/{id}/retire` | manage | `expected_row_version`, `change_reason`; leaves active lists, keeps history |
| `POST` | `T/{id}/links` | manage | `resource_kind` `LEGAL_PROFILE`, `GOVERNING_BODY`, `GOVERNANCE_MEMBER` or `INSTITUTIONAL_APPOINTMENT`, `target_id` (same Trust, else `404`), optional `document_version_id`, `link_role`; duplicate `409`. Never changes the linked record |

No deletion route exists (`405`). Validity is resolved from the dates and the Trust-local day; there are no notifications.

**Frontend handling (`TRUST-FE-017`, 17 December 2026):** all ten operations have clients (`web/src/lib/api/trust-documents.ts`); uploads are multipart and the download is read as a file and held in memory. The register shows validity, file, scan and institutional verification as four separate facts. There is no Trust document verification route, so none is offered. In development the stub scanner leaves versions `UNSCANNED` (downloadable outside production); the UI never presents them as clean.

### Governing bodies, members and appointments (`TRUST-016`, candidate `0038`)

Base `G` = `/api/v1/organizations/{organization_id}/governance-register`. Trust-level only (a School workspace is refused with `403`). Permissions are the new non-School `trust_governance.view` and `trust_governance.manage`, held by the Trust Super Administrator; `committee.*`, `organization.*` and `trust_legal.*` grant nothing here, and the permissions cannot be held for one School. The records are the shared `SCH-028` body, person and appointment tables at Trust (`TENANT`) scope, so no parallel register exists. **A record never creates an account, grants a permission or confers signing authority, and ending one never changes access.**

| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET` | `G/options` | view | Body types, **suggested** designations (free text is allowed), cessation kinds, tenure states |
| `GET` | `G/overview?as_of=` | view | Every body (retired included) with the appointments in force on `as_of` (default today, organization-local) |
| `GET`, `POST` | `G/bodies` | view; manage | `body_code` (unique per Trust, upper-cased; `409` on a duplicate, also for a retired body), `name`, `body_type`, `description`, `established_on` |
| `GET`, `PATCH` | `G/bodies/{id}` | view; manage | PATCH with `expected_row_version`: name, description, body type, establishment date. The code is permanent. A retired body is closed (`409`) |
| `POST` | `G/bodies/{id}/retire` | manage | `409` while the body has a current or future ACTIVE appointment; nothing is ended automatically |
| `GET`, `POST` | `G/members` | view; manage | Reusable profile: name, optional contact, occupation, correspondence address, notes, optional `membership_id` (a link, never a grant). No account, Aadhaar, PAN or banking data |
| `GET`, `PATCH` | `G/members/{id}` | view; manage | Deactivation is refused (`409`) while the member has a current or future appointment |
| `GET`, `POST` | `G/appointments` | view; manage | List filters `body_id`, `person_id`, `state` (`CURRENT`, `FUTURE`, `PAST`, `CANCELLED`), `as_of`, `representatives_only`, `office_bearers_only`. Each item carries a derived `tenure_state` |
| `GET`, `PATCH` | `G/appointments/{id}` | view; manage | PATCH: reference, notes, tenure label, office-bearer flag, representation purpose, or the recorded end of an ACTIVE tenure with `change_reason`. Designation, start, body and member never change |
| `POST` | `G/appointments/{id}/end` | manage | `cessation_kind` `RESIGNED`, `REMOVED` or `TENURE_COMPLETED`, `cessation_date` (last day of tenure, not in the future), `reason` (optional only for completion) |
| `POST` | `G/appointments/{id}/cancel` | manage | A future appointment only; the record is kept |

- **Interval convention:** `effective_to` is the last day of tenure; `effective_to >= effective_from` (`422` otherwise). Two periods overlap when they share any day.
- **Overlap (`409`):** the same member, body and designation (case and spacing ignored) in an overlapping period, counting ACTIVE and ENDED records and ignoring CANCELLED ones. A body-level lock serialises concurrent writers. Different designations, adjacent periods and different bodies are allowed; there is no single-holder rule or minimum count.
- **Dates (`422`):** not before 1900, not more than five years ahead, not before the body's `established_on`; `appointed_on` (default the start) cannot follow the start. Past starts and ends are accepted (historical onboarding); a past tenure that was never closed reads `PAST`, never `CURRENT`.
- **Reappointment:** always a new record; the ended one keeps its dates, `planned_effective_to`, `cessation_kind` and `end_reason`.
- **Representatives:** `is_authorized_representative` with a mandatory `representation_purpose` on an ordinary appointment; filter with `representatives_only`.
- **Not provided:** deletion (`405`), meetings, minutes, voting, signatures, documents (`TRUST-017`).
- **Frontend handling (`TRUST-FE-016`, 17 December 2026):** 14 of the 17 operations have clients (`web/src/lib/api/governance-register.ts`); the single-record `GET`s of a body, member and appointment are not used because list and overview carry full records. Representatives use `appointments` with `representatives_only`; offices are the `designation` text. Ending an appointment uses the inclusive last day of tenure, so an appointment ended today still reads `CURRENT` until tomorrow.
- **Audit:** `governance_body.created/updated/retired`, `governance_member.created/updated`, `governance_appointment.recorded/updated/ended/cancelled`: identifiers, designation, dates, changed field names; never names or contact details.

### Trust templates and adoption (`TRUST-018`, candidate `0040`)

`T` = `/api/v1/organizations/{organization_id}/trust-templates` (Trust level; a School workspace is refused with `403`). `S` = `/api/v1/organizations/{organization_id}/schools/{school_id}/trust-templates` (School workspace). New non-School permissions `trust_template.view` and `trust_template.manage` (Trust Super Administrator only). School-side calls reuse `academic.view` (list, history) and `academic.manage` (preview, adopt). A Trust's templates are visible only inside that Trust; product-seeded templates (`organization_id` NULL) stay read-only and visible to all. Lifecycle names: `DRAFT`, `PUBLISHED` (database `ACTIVE`), `RETIRED` (database `INACTIVE`).

| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET` | `T/product-templates` | view | Product starters (template, board, current version id) that may be copied |
| `GET` | `T` | view | Paginated; filters `q`, `status` (`ACTIVE`, `RETIRED`), `board_id`; shows latest published version and whether a draft exists |
| `POST` | `T` | manage | `template_code` (unique in the Trust, case-insensitive), `name`, `source_kind` `BLANK` (with `structure`), `PRODUCT_COPY` (`product_version_id`) or `SCHOOL_SNAPSHOT` (`school_id`, `config_id`, same Trust, source unchanged, codes only). Creates the template and its draft version 1 |
| `GET` / `PATCH` | `T/{template_id}` | view / manage | Detail with versions; `PATCH` name, description, board (`expected_row_version`); a retired template is closed (`409`) |
| `GET` / `PATCH` | `T/{template_id}/versions/{version_id}` | view / manage | Version with `structure`, `validation_errors`; only a draft can be edited (`409` otherwise). A draft may be incomplete; publishing re-validates |
| `POST` | `T/{template_id}/versions` | manage | New draft copied from a published version (`from_version_id`); one draft at a time (`409`) |
| `POST` | `T/{template_id}/versions/{version_id}/publish` | manage | Validates, then makes the version immutable (service and database trigger); invalid or empty `422` |
| `POST` | `T/{template_id}/retire` | manage | `reason`; blocks new adoption, keeps versions, history and adopted configurations |
| `GET` | `T/adoptions` | view | Adoption history across the Trust; filters `template_id`, `school_id` |
| `GET` | `S` | `academic.view` | Published Trust templates available for adoption |
| `POST` | `S/preview` | `academic.manage` | `template_version_id`, `config_code`, `name`, `effective_from`, optional `effective_to`, `activate`: `will_create`, `will_reuse`, `conflicts`, `can_adopt`, `next_config_version`; writes nothing |
| `POST` | `S/adopt` | `academic.manage` | Same body. Atomic: a new School-owned configuration plus masters; any conflict returns `409` and changes nothing |
| `GET` | `S/adoptions` | `academic.view` | This School's adoption history |

- **Structure format:** the SCH-010 keys (`departments`, `streams`, `levels`, `classes` with `sections`) plus `mediums`, `subjects`, `medium_assignments` (CONFIG, CLASS or STREAM targets), `offerings` (with an in-template `ref`) and `groups` (items are offering refs). Everything is addressed by business code; no ids. Settings, policies, working patterns, shifts, calendar, years, terms, fees and unknown keys are refused (`422`). Progression rules and section-level curriculum are not templated.
- **Conflicts:** a School master with the same code is reused only when it is active with the same name (and category for subjects); otherwise (`EXISTS_DIFFERENT`, `EXISTS_NOT_ACTIVE`, `EXISTS_INACTIVE`) adoption is refused. An active locked configuration blocks an overlapping activation (`ACTIVE_OVERLAP_LOCKED`). Nothing is merged automatically.
- **Provenance and history:** `school_academic_config.source_template_version_id`, creator and date; history is derived from it (no new table). The legacy `POST .../academic-configs/from-template` still works, now limited to product templates and the caller's own Trust templates; Trust templates use the strict conflict rules.
- **Audit:** `academic_template.created/updated/retired`, `academic_template_version.created/updated/published` (subject: the template), `academic.config.adopt_template`.

**Frontend handling (`TRUST-FE-018`, 17 December 2026):** all fifteen operations have clients (`web/src/lib/api/trust-templates.ts`; coverage baseline 217 → 202). Observed Backend behaviour the screens rely on: the Trust `GET /{id}` and version routes resolve **Trust-owned templates only**, so a product template's content and versions cannot be read (product templates are offered as list plus `PRODUCT_COPY`); the detail response carries no published-version summary (the list does), so the detail screen derives it from the versions; `SCHOOL_SNAPSHOT` creation is offered through the School list and the existing read-only `GET /schools/{id}/academic-configs` (baseline 201); `board_id` is optional in every mode and has no Trust-level list, so it is not offered. Adoption always names the selected `template_version_id`; the School preview is shown before the adopt action and a conflict (`can_adopt` false, or a late `409`) leaves nothing changed.

### Trust branding and official institutional identity (`TRUST-019`, activated as `0041` on `school_erp_dev`, 17 December 2026)

`B` = `/api/v1/organizations/{organization_id}/trust-branding` (Trust level; a School workspace is refused with `403`). Permissions: non-School `trust_branding.view` and `trust_branding.manage` (Trust Super Administrator only; managing does not imply viewing). School `branding.*` and `trust_document.*` grants give no access here. The SCH-030 branding table and lifecycle are reused at Trust scope: a branding version is `DRAFT`, then `ACTIVE` (effective-dated; a later version replaces the earlier from its `effective_from` with `replace_active`), then `RETIRED`. A change is a new version; an activated version is never edited.

| Method | Path | Permission | Notes |
|---|---|---|---|
| `GET` | `B` | view | All versions, newest first |
| `POST` | `B` | manage | New `DRAFT`: `display_name`, `secondary_display_name`, `tagline`, `primary_color_hex`, `secondary_color_hex`, `accent_color_hex` (`#RRGGBB`), `logo_version_id`, `website` (http/https), `header_text`, `footer_text`, `letterhead_json`, `effective_from`, `effective_to`, `change_reason`. Legal name, registration, address, phone and email are refused (`422`) |
| `GET` / `PATCH` | `B/{profile_id}` | view / manage | `PATCH` edits a `DRAFT` only (`expected_row_version`); an activated version is `409` |
| `POST` | `B/{profile_id}/activate` | manage | `expected_row_version`, `replace_active`; overlapping active version without it `409` |
| `POST` | `B/{profile_id}/retire` | manage | Only a draft or a not-yet-effective version; history is kept |
| `POST` | `B/logo` | manage | Multipart `file` (PNG or JPEG, content-checked, 5 MiB), `change_reason`. Appends the next version of the Trust logo (a Trust `BRAND_LOGO` document); it applies only when a branding version references it, so a rejected or failed upload changes nothing |
| `GET` | `B/logo/versions` | view | Every logo version with `used_by_branding` |
| `GET` | `B/logo?version_id=` | view | The logo in effect today, or a chosen earlier version; `404` when none; `nosniff`, `no-store`, no storage details |
| `GET` | `B/identity?as_of=` | view | Official identity for future documents: display names and presentation from branding; `registered_name`, `address_lines`, telephone and email read from the Trust legal profile revision in force (else the Organization record) with their sources; nothing is copied or stored |
| `GET` | `/api/v1/organizations/{organization_id}/schools/{school_id}/branding/effective?as_of=` | School `branding.view` | Effective presentation values per School: own value first, then the Trust's, for `logo`, colours and `tagline` only, each with `sources` (`SCHOOL`, `TRUST`, `NONE`). `identity` is always the School's own legal name, display name, contact, header and footer |
| `GET` | `.../branding/effective/logo` | School `branding.view` | Bytes of the logo that applies (own or inherited) |

- **Precedence and flags:** a School's own presentation value always wins; Trust branding is never mandatory. `allow_school_override` is stored but **currently inactive** (it does not affect resolution).
- **Concurrency:** concurrent first logo uploads serialize on the organization lock; both succeed (`201`) and produce versions `1` and `2` of one Trust logo document.
- **SCH-030 compatible:** School profiles gain optional `secondary_display_name`, `tagline`, `accent_color_hex`; everything else is unchanged.
- **Audit:** `institutional_branding_profile.created/updated/activated/retired`, plus the shared document events for logo uploads and downloads (no file names, paths or keys).

**Frontend handling (`TRUST-FE-019`, 18 December 2026):** twelve operations have clients (`web/src/lib/api/trust-branding.ts`: the ten Trust operations and the two School `branding/effective` reads; coverage baseline 201 → 189). Observed behaviour the screens rely on: the website is returned only in `contact_override_json.website`; the identity route's `as_of` is the Trust's own current date and decides which version the screen calls "In effect"; an overlapping activation needs `replace_active`, otherwise `409`; there is no options route for logo limits, so PNG/JPEG and 5 MiB are stated in the Frontend from this contract. `allow_school_override` is neither sent nor shown. The School `branding-profiles` operations (SCH-030) remain without a client.

**Frontend handling (`SCH-FE-023-024`, 18 December 2026):** `web/src/lib/api/curriculum.ts` covers teaching mediums, medium assignments and effective mediums, subjects, curriculum offerings and subject groups (19 operations; coverage baseline 142 → 123). Group item retirement is deferred until item ids can be read (`RISK-SF-009`). Observed behaviour: teaching mediums carry no language attribute; a subject's department can be changed but not cleared; deactivating or retiring a medium or subject leaves existing assignments and offerings in place; assignments and offerings have no effective dates; mutations are refused on locked or archived configurations.

**Subject group members (`SCH-FE-024-R1`, 18 December 2026):** every subject group response (list, create, update, retire) now carries `items`: the group's ACTIVE memberships (`id`, `group_id`, `offering_id`, `display_order`, `status`, scope ids) ordered by `display_order`, read in one query. Removal is the existing `POST .../subject-groups/{group_id}/items/{item_id}/retire` (no body; `409` if an active configuration's group would fall below `min_select`, or the configuration is locked or archived). This supersedes the deferral recorded above; coverage baseline 123 → 122.

## Part IX — RBAC APIs (`RBAC-025`–`030`, `RBAC-DB-BE-REMEDIATION-001`, `0044`–`0047`)

Base `B` = `/api/v1/organizations/{organization_id}`. Request and response schemas: `web/tests/contract/openapi.json`. Permission relationships: the permission-to-API mapping in the Reports folder.

| Method | Path | Authorization | Notes |
|---|---|---|---|
| `GET` | `B/permissions` | `role.view` | Adds module, scope applicability, sensitivity and delegation eligibility. Static metadata is not a guarantee |
| `GET` `POST` `PATCH` | `B/roles`, `B/roles/{id}` | `role.view` / `role.manage` + ceiling | `role.manage` holders see and may reactivate their School's inactive roles |
| `POST` | `B/roles/{id}/impact-preview` | `role.manage` | Same checks as the amendment; read-only; counts effective, scheduled, inactive and lapsed assignments. Not a guarantee under concurrent change |
| `GET` `POST` `PATCH` | `B/members/{id}/permission-overrides` | `role.view` / `role.assign` + ceiling | Adds `effective_state`. School viewers: current School members only, Trust reasons withheld (`reason: null`) |
| `GET` | `B/members/{id}/effective-access?permission=` | `role.view` | Adds `independent_allowed`, `record_restricted` and `entitlement`. `record_restricted` is true for a student permission while a record `DENY` is in force for the member (at the School asked about, or at any School when none is given); `allowed` is unchanged, and the exceptions themselves stay behind `role.manage` at `.../record-access`. `entitlement.requires_partner_school` is true for transfer request, decide and complete, which also need the module at the other School |
| `GET` | `B/members/{id}/effective-access-inventory?school_id=` | `role.view` | All permissions, each with `record_restricted`; `authority_level`, sources, resource authority, approval delegations, conditional CampusAdministrator authority |
| `GET` `POST` | `B/delegations`, `B/approval-delegations`, `B/schools/{id}/acting-authority` | list: access read; create: `role.assign` + the permission | `effective_state` may be `INEFFECTIVE` with `ineffective_reason`. `403` without authority; `409` for non-member recipient or unappointed Principal |
| `POST` | `.../{delegation_id}/revoke` | original grantor while associated, or `role.assign` | Each route accepts only its own kind and School (`404` otherwise) |
| `GET` | `B/authorization-audit` | `audit.view` | `subject_type`, `subject_id` (needs type), `membership_id`, `role_id`, `limit`, `offset`; `total` is the full match count |
| `GET` `POST` | `B/sod-rules` | `role.view` / `role.manage` | |
| `GET` | `B/module-entitlements` | tenant member | Platform grant and revoke operations are under `/api/v1/platform` |

**PO-20 (22 December 2026).** A continuing delegation that lost required authority or association never resumes. Ended by an administrative change: `status` `REVOKED`, `revocation_reason` starting `Ended automatically (PO-20, ...)`, audit action `permission_delegation.<kind>.lapsed`. Lost by time, account deactivation or a past emergency suspension: `effective_state` `INEFFECTIVE`, `ineffective_reason` `AUTHORITY_LAPSED`. A role edit may be refused with the time-unverified error while the clock cannot prove a past gap.

## Part X — Teaching assignment APIs (`RBAC-014-R2-S1`, candidate `0048`)

`B` = `/api/v1/organizations/{organization_id}/schools/{school_id}`. Writes need `teaching_assignment.manage` held independently; reads need `teaching_assignment.view` or `.manage`. No route gives access to student data.

| Method | Path | Notes |
|---|---|---|
| `GET` | `B/teaching-assignments` | `academic_year_id`, `class_id`, `membership_id`, `include_closed`, `limit` (max 200), `offset`; returns `items`, `total` |
| `POST` | `B/teaching-assignments` | `membership_id`, `academic_year_id`, `responsibility` (`CLASS_TEACHER`/`SUBJECT_TEACHER`), `class_id`, optional `section_id` (omitted = whole class), `subject_id` (subject teacher only), `starts_on`, `ends_on` (default: today to year end), `reason`. `teacher_name` only when the account has no name |
| `POST` | `B/teaching-assignments/history` | Already-ended teaching (`ends_on` before today), for a member or a named person without an account; born `ENDED` |
| `GET` | `B/teaching-assignments/{id}` | `state`: `SCHEDULED`, `CURRENT`, `EXPIRED`, `ENDED`, `CANCELLED`; `staff_active` |
| `POST` | `B/teaching-assignments/{id}/end`, `/cancel` | `expected_row_version`, `reason`. End a started assignment; cancel one not yet started |
| `GET` | `B/teaching-staff` | Active School staff other than the caller: `membership_id`, `teacher_name`; needs `.manage` |

Refusals: `403` not permitted or self-assignment; `404` wrong School, membership, class or section; `409` overlap, unconfigured or wrong-state year, subject not offered, stale version; `422` dates or field rules. Changing an academic year's configuration is refused (`409`) once teaching is assigned in it.

## Part Y — Teacher view, record exceptions and contact privacy (`RBAC-014-R2-S2`..`S7`, candidate `0049`, `0050`)

All under `/api/v1/organizations/{organization_id}/schools/{school_id}`. Responses are `Cache-Control: no-store`. Request and response fields: `web/tests/contract/openapi.json`.

| Method and path | Who | Notes |
|---|---|---|
| `GET /my-classes`, `GET /my-students`, `GET /my-students/{student_id}` | Active staff with an assignment or record `ALLOW` in force | Current year only; `class_id`, `section_id`, `limit` (max 100), `offset`. Outside coverage: `404` |
| `GET /my-students/{student_id}/guardians` | Same | `contact_status` `AVAILABLE`, `RESTRICTED`, `NOT_ENABLED` or `NOT_PERMITTED`; contact views are audited |
| `GET /academic-history/years`, `.../{year}/students`, `.../{year}/students/{student_id}`, `.../{year}/teachers` | Active staff with a teaching relationship | `CLOSED` and `ARCHIVED` years; no guardian or identifier fields |
| `GET`, `POST /record-access`; `POST /record-access/{id}/revoke` | `role.manage` (independent); `ALLOW` also needs the six view permissions | `ALLOW`/`DENY` over `CLASS`, `SECTION` or `STUDENT`; never for yourself |
| `GET`, `PUT /teacher-access-setting` | `student_relationship.manage` | Enabling needs `restrictions_reviewed: true`; `expected_row_version` 0 the first time |
| `PUT /teaching-staff/{membership_id}/work-contact` | `teaching_assignment.manage` | Professional contact; never a sign-in identifier |
| `PUT /students/{student_id}/guardians/{relationship_id}/contact-restriction` | `student_relationship.manage` | `NONE` or `WITHHOLD` with reason |

`GuardianOut` gains `contact_restriction`. A person under a record `DENY` receives `403` `RECORD_RESTRICTION_FAIL_CLOSED` from student operations that cannot be confined to permitted students (reports, exports, imports, people search and other School-wide operations).

`can_edit_subject_marks` (`app/teaching/marks.py`) is a service contract for a future Examination module. It has no endpoint.

## Part Z — RBAC remediation changes (`RBAC-FE-REMEDIATION-001`, no migration)

`O` = `/api/v1/organizations/{organization_id}`. Schemas: `web/tests/contract/openapi.json`.

| Method and path | Who | Notes |
|---|---|---|
| `POST O/members/{id}/suspend`, `/restore` | `membership.manage` and everything the member holds | `expected_row_version`. Not yourself or a Super Admin. Access is refused per request while suspended; sign-in sessions are not ended |
| `GET O/members/{id}/removal-impact` | as removal | Optional `school_id`. Read-only counts and known refusals; not a prediction of the last-administrator rule |
| `GET O/schools/{school_id}/teaching-staff/{membership_id}/work-contact` | `teaching_assignment.manage` | Recorded work email and phone |
| `POST O/roles/{id}/copy` | unchanged | Optional `permissions`; provenance kept |
| `GET O/sod-rules` | `role.view` | With `school_id`: that School's role viewers, School-applicable rules only |
| `GET O/authorization-audit` | unchanged | `actor_user_id`, `from_date`, `to_date` (institution dates, inclusive; years 2000-2999) |

Responses also gain: `can_revoke` (delegation lists), `effective_state` (role-assignment list), `resource_scopes` (permission list); `active_assignment_count` is now filled on role list and read.
