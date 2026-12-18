# VEENAKSHARA — Application Security

**Established:** 11 December 2026 by `SECURITY-FOUNDATION-001` (SEC-BOT-001, SEC-APP-001, SEC-DATA-001).
**Status:** IMPLEMENTED and VERIFIED in local disposable environments. **Not yet accepted by the Product Owner.** Not production-qualified.
**Reference:** OWASP ASVS 4.0 Level 2 was used as a review checklist only. **VEENAKSHARA makes no ASVS or other compliance claim.**

This document records how the application defends itself, what was verified, and the rules that future modules must follow. Product decisions remain in [ARCHITECTURE-DECISIONS.md](ARCHITECTURE-DECISIONS.md). Nothing here is an approved product decision unless it is marked **APPROVED**. Where an item is an engineering choice made under the `SECURITY-FOUNDATION-001` assignment, it is marked **ENGINEERING (pending PO acceptance)**.

---

## 1. Layers of defence

| Layer | Where | What it does | What it does not do |
|---|---|---|---|
| Edge (future) | Cloudflare in front of the origin | DDoS absorption, WAF, edge rate limiting, TLS (see §9) | Not configured; no production Cloudflare change is authorized |
| Bot check | Cloudflare Turnstile, verified by the API | Raises the cost of automated abuse of public, unauthenticated, costly operations | It is **not authentication**, not a rate limiter and not a WAF |
| Request controls | FastAPI | Pre-auth and session CSRF, shared rate limits, OTP cooldowns, sessions, reauthentication | — |
| Authorization | Service layer (`app.authz`) | Tenant, school and action permissions; support grants; platform operator gate | — |
| Response headers | API middleware and Next.js config | CSP, framing denial, nosniff, referrer and permissions policies, no-store, HSTS in production | — |
| Database | MariaDB | Parameterized SQL; separate app / authority / migrator accounts with minimal grants | — |

---

## 2. Bot protection — Cloudflare Turnstile (SEC-BOT-001)

### 2.1 Policy

- **Provider:** Cloudflare Turnstile only. No other CAPTCHA provider is used.
- **Widget mode:** **Managed** is the intended production widget setting. It is configured in the Cloudflare dashboard when the production widget is created; no production widget exists yet.
- **Server-authoritative:** the browser widget only produces a token. The API decides, after verifying the token with Cloudflare Siteverify.
- **Only where abuse costs something:** public, unauthenticated operations that try a password, send a message (email/SMS one-time code or recovery mail), or create an identity.
- **Never on authenticated routine work.** Signed-in users are never challenged.
- **One challenge per step.** A journey is not challenged twice without a security reason. Each token is single-use, so a new token is taken for each protected submission. The widget refreshes itself; the user is asked to act only when Cloudflare's managed mode decides to show an interaction.

### 2.2 Protected operations

| Operation | Route | Action | Why |
|---|---|---|---|
| Password sign-in (identifier + password) | `POST /api/v1/auth/login/password` | `login` | Credential stuffing / password guessing |
| Username sign-in (legacy alias) | `POST /api/v1/auth/login/username` | `login` | Same handler as above |
| Email sign-in code | `POST /api/v1/auth/login/email/otp` | `login` | Sends an email; enumeration and cost |
| Mobile sign-in code | `POST /api/v1/auth/login/mobile/otp` | `login` | Sends an SMS (cost, toll fraud) |
| Username registration | `POST /api/v1/auth/register/username` | `register` | Creates an identity |
| Email registration code | `POST /api/v1/auth/register/email/otp` | `register` | Sends an email; creates an identity later |
| Mobile registration code | `POST /api/v1/auth/register/mobile/otp` | `register` | Sends an SMS (cost, toll fraud) |
| Password recovery request | `POST /api/v1/auth/password/forgot` | `password_recovery` | Sends a recovery email |

Invitation-based registration uses the same registration routes, so it is covered.

### 2.3 Operations deliberately not challenged

The structural test `tests/test_route_security_structural.py::test_every_public_mutation_has_a_reviewed_bot_check_decision` enforces this list. It fails when a new public mutation has no recorded decision.

| Route | Reason |
|---|---|
| `GET /auth/login/callback` (external identity) | The identity provider authenticates; no password or message |
| `POST /auth/username-availability` | Read-only, no CSRF, rate limited; a challenge on every keystroke would be unusable. Enumeration is bounded by the rate limit. |
| `POST /auth/login/email/verify`, `/login/mobile/verify` | Completes a code already sent behind a challenge; per-code attempt limits apply |
| `POST /auth/register/email`, `/register/mobile` (intent) | Records intent only; the costly send happens at `/otp`, which is challenged |
| `POST /auth/register/email/verify`, `/register/mobile/verify` | Completes a code already sent behind a challenge |
| `POST /auth/password/reset` | Needs the single-use recovery token sent by the challenged request |
| `POST /auth/invitations/check` | Needs an unguessable invitation token; rate limited |
| Contact-verification codes for a signed-in user | Authenticated, CSRF-protected and rate limited; authenticated users are not challenged |

### 2.4 Server verification

Implemented in `backend/app/authn/turnstile.py`:

1. Missing header `X-Turnstile-Token` → `403 BOT_CHECK_REQUIRED`. Malformed (over 2,048 characters or unexpected characters) → `403 BOT_CHECK_FAILED`. Neither reaches Cloudflare.
2. **Local replay guard:** the SHA-256 digest of each token is recorded for 300 s in the shared rate-limiter store. A second use → `403 BOT_CHECK_FAILED`. Cloudflare's own duplicate detection is eventually consistent, so this closes that gap. The guard is skipped **only** with Cloudflare's published test secrets, because Cloudflare's test site keys always issue the same dummy token. Those secrets are refused in staging/production. This was found by the browser regression: the guard refused every protected request after the first on a test-key stack.
3. **Siteverify:** `POST https://challenges.cloudflare.com/turnstile/v0/siteverify` (form-encoded) with `secret`, `response`, `remoteip` and an `idempotency_key`. Bounded timeout (default 5 s, 1–10 s allowed).
4. **Rejections:**
   - `success: false` → `403 BOT_CHECK_FAILED`. `timeout-or-duplicate` is logged separately as expired/duplicate.
   - **Hostname** not in `SCHOOL_ERP_TURNSTILE_EXPECTED_HOSTNAMES` → refused.
   - **Action** not the operation's expected action → refused. A `login` token cannot be used for `register`.
   - Hostname and action checks are skipped only with Cloudflare's published *test* secrets, which return a fixed hostname and no action. Those secrets are refused in staging and production.
5. **Provider failure fails closed:** timeout, network error, non-200, malformed JSON, `internal-error` or `bad-request` → `503 BOT_CHECK_UNAVAILABLE`. Secret-configuration errors are logged at error level and also return 503. **There is no silent bypass.**
6. **Failure limiter:** each refused token counts against `turnstile_failure` (10 per client IP / 20 per actor per 5 min). Past that → `429 RATE_LIMITED`, without calling Cloudflare.
7. **Ordering:** pre-auth CSRF → bot check → existing rate limits → business logic. Nothing is created and no message is sent on refusal. The existing login, OTP and recovery rate limits are unchanged and still apply to requests with valid tokens.
8. **Logging:** only the action and a reason code. Never the token, secret, identifier or IP address.

### 2.5 Configuration

| Variable | Where | Meaning |
|---|---|---|
| `SCHOOL_ERP_TURNSTILE_MODE` | API | `off` (default in development/test) or `enforce`. **Staging and production refuse to start unless `enforce`.** |
| `SCHOOL_ERP_TURNSTILE_SECRET_KEY` | API only (secret store) | Required when enforced. **Cloudflare test secrets are refused in staging/production.** Redacted from `repr`. |
| `SCHOOL_ERP_TURNSTILE_EXPECTED_HOSTNAMES` | API | Comma-separated. **Required in staging/production.** |
| `SCHOOL_ERP_TURNSTILE_TIMEOUT_SECONDS` | API | 1–10, default 5 |
| `SCHOOL_ERP_TURNSTILE_VERIFY_URL` | API | Staging/production accept only the official Siteverify URL. Elsewhere only a loopback URL (for tests) is accepted. |
| `NEXT_PUBLIC_TURNSTILE_SITE_KEY` | Web build | Public site key. When absent, the widget is not rendered (development default). |

The expected actions are fixed in code (`login`, `register`, `password_recovery`); they are not configurable, so a misconfiguration cannot widen them.

**The secret key never appears** in frontend bundles, `NEXT_PUBLIC_*` variables, browser responses, source-controlled configuration, logs, screenshots or documentation. Source and docs contain only Cloudflare's *published* test keys and one obviously synthetic value used in unit tests.

### 2.6 Frontend

- `web/src/lib/turnstile.ts` loads `api.js?render=explicit` once.
- `web/src/components/auth/bot-check.tsx` provides `BotCheck` and the `useBotCheck(action)` hook. They are used by sign-in (password step and sending a sign-in code), registration (username, code sending) and forgot-password.
- **Accessibility:** a labelled container plus a live status line ("Checking…", "Automated-access check complete.", "expired", "could not load") with a "Try the check again" button. Submit stays disabled until a token exists, which prevents duplicate submission.
- **Responsive:** `size: flexible`; verified at 375 px with no overflow.
- **Refresh:** `refresh-expired` and `refresh-timeout` are `auto`. Each token is consumed once and the widget resets after every submission.
- **Branding:** light theme, matching the existing auth card; no other branding change.

### 2.7 Tests

| Kind | File | Notes |
|---|---|---|
| Unit, mocked Siteverify (no DB) | `backend/tests/test_sec_foundation_001_unit.py` | Configuration policy; success; missing, malformed, invalid, expired/duplicate, replayed; hostname and action mismatch; timeout; malformed and non-200 responses; test secrets refused in production; HTTP refusals on all 8 routes; CSRF before bot check; failure limiter; disabled mode; no token/secret in logs |
| Integration, mocked Siteverify (disposable MariaDB) | `backend/tests/test_security_foundation_001.py` | Registration and sign-in with tokens; nothing created on refusal; replay; login rate limit still enforced with valid tokens; recovery and sign-in-code flows |
| **Real provider** (opt-in, kept apart from mocked tests) | `backend/tests/test_turnstile_provider.py` | `SCHOOL_ERP_TURNSTILE_PROVIDER_TEST=1`. Calls Cloudflare's real Siteverify with Cloudflare's published test secrets (pass / fail / expired). Not collected in the regular suite (`tests/conftest.py`), so "a skipped test fails the run" stays strict. |
| Component (Vitest) | `web/tests/components/bot-check.test.tsx` | Rendering, states, token use and reset, disabled mode |
| Browser (Playwright, real widget with the test site key) | `web/e2e/security.spec.ts` plus every existing auth/Trust/brand/mobile spec | Run the harness with `-Turnstile`. Every protected step in the existing journeys passes through the real widget and real Siteverify (always-pass test secret). The widget appears only where needed and reaches "complete"; no CSP violations; the API refuses missing and malformed tokens. Siteverify *rejection* cannot be shown with the always-pass secret; it is proven by the opt-in provider test with the always-fail secret. |

---

## 3. Security headers and CSP (SEC-APP-001)

### 3.1 API (`backend/app/security_headers.py`)

Every response gets these headers (the application does not override headers a route has already set):

- `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`. The API serves JSON only. The policy is relaxed only on `/docs` and `/redoc`, which are **disabled in staging/production**.
- `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
- `Permissions-Policy`: accelerometer, camera, geolocation, gyroscope, magnetometer, microphone, payment and usb are all disabled.
- `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`.
- `Cache-Control: no-store` on every API response.
- `Strict-Transport-Security: max-age=31536000` **only in staging/production**. It is never sent on local HTTP, so localhost is never pinned to HTTPS.

### 3.2 Web (`web/security-headers.mjs`, applied in `web/next.config.ts`)

```
default-src 'self';
script-src 'self' 'unsafe-inline' https://challenges.cloudflare.com;   ('unsafe-eval' added only by `next dev`)
style-src 'self' 'unsafe-inline';
img-src 'self' data: blob:; font-src 'self'; connect-src 'self';
frame-src https://challenges.cloudflare.com;
worker-src 'self' blob:; manifest-src 'self'; media-src 'self';
object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none';
upgrade-insecure-requests                                           (HTTPS deployments only)
```

The page also sends `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, `Cross-Origin-Opener-Policy: same-origin`, and HSTS when `SCHOOL_ERP_HTTPS_ONLY=true`. Authenticated application paths keep `Cache-Control: no-store`.

There are no wildcards. Exactly one external origin is allowed, Cloudflare Turnstile.

### 3.3 Documented CSP exceptions

| Exception | Why | Evidence | Path to remove |
|---|---|---|---|
| `script-src 'unsafe-inline'` | Next.js 16 with Cache Components / Partial Prerendering emits inline bootstrap scripts in static shells. Nonce-based CSP needs fully dynamic rendering and is incompatible with PPR (Next.js CSP guide, bundled with the installed version). | When the directive was removed: 11 inline-script violations; the page never hydrated (stuck on "Loading…") | Re-evaluate when Next.js supports hashes or nonces with PPR, or when SRI leaves experimental status |
| `style-src 'unsafe-inline'` | Next.js and React inject inline styles | Standard Next.js requirement | Same as above |
| `'unsafe-eval'` | `next dev` only, for React Refresh | Never present in a production build (checked by `security.spec.ts`) | — |

**Compensating controls for `'unsafe-inline'`:**
- No `dangerouslySetInnerHTML` or HTML rendering of user content.
- React escaping.
- Exactly one external script origin.
- `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`, `frame-ancestors 'none'`.
- `connect-src 'self'`, so injected script cannot send data to other origins by fetch.

### 3.4 Enforcement verified

- Header values were read from real responses (browser and Playwright), on pages and the API.
- With the policy enforced, the application hydrated and the Turnstile widget completed, with no CSP violations in the console.
- An attempt to frame `/login` shows nothing.

---

## 4. Authentication and session controls (verified, not changed)

`SECURITY-FOUNDATION-001` re-verified these existing controls in a targeted way. They are recorded in [completed-work/AUTHENTICATION.md](completed-work/AUTHENTICATION.md).

| Control | Status |
|---|---|
| Session cookie `HttpOnly`, `SameSite=Lax`, `Secure` by default (only `SCHOOL_ERP_COOKIE_SECURE=false` turns it off, for local HTTP); opaque server-side session; 8 h absolute / 30 min idle | Unchanged; covered by existing tests |
| Logout and session revocation invalidate server-side | Unchanged; covered by existing tests and browser acceptance |
| Password change and recovery revoke other sessions; recovery tokens are single-use and expiring | Unchanged; covered |
| Reauthentication freshness for sensitive actions | Unchanged; covered |
| Session and pre-auth CSRF on every mutation | Unchanged; structural test fails on any unguarded mutation |
| Login, OTP and recovery rate limits; limiter outage fails closed (503) | Unchanged; re-verified with valid Turnstile tokens (still 429) |
| Verified-contact rules; generic answers that do not reveal whether an account exists | Re-verified for recovery and sign-in code |
| Platform operator verified-email gate | Unchanged (`FOUNDATION-CLOSURE-002-ACCEPT`); covered |
| No TOTP/MFA (`AUTH-SEC-004`); no alternative privileged sign-in path | Confirmed; none added |

---

## 5. Sensitive data in logs and responses

- **Never logged or returned:**
  - passwords, one-time codes, session IDs, recovery tokens, invitation tokens;
  - Turnstile secrets and tokens;
  - database credentials.
- SQLAlchemy runs with `hide_parameters=True`, so bound values never appear in database errors or logs.
- Error responses use the generic envelope `{code, message, details, correlation_id}`. Internal errors show no stack traces.
- Delivery adapters log generic outcomes, not addresses or codes. Capture adapters exist in development/test only.
- The frontend has no `console.*` calls and writes nothing to `localStorage` or `sessionStorage`.
- **Workspace context (`FE-WORKSPACE-001`):** the server-issued `X-Workspace-Context` token is held only in JavaScript memory of the tab, never stored, logged or exposed to screens; it is dropped on sign-out, session end, workspace switch and any server context fault. Institutional requests for an organization are not sent without that organization's context, and answers that arrive after a workspace change are discarded.
- The e2e harness runs uvicorn with `--no-access-log`.
- **Rule for future code:** log identifiers (`user_id`, `organization_id`, `correlation_id`), never contact details, names or student data.

---

## 6. SQL injection and database privileges (SEC-DATA-001)

### 6.1 Review findings (11 December 2026)

- **No raw SQL is built from user input.** All application queries use the SQLAlchemy expression language with bound parameters.
- `text()` appears only in constant server defaults.
- Every `order_by` uses fixed model columns. **No user-controlled sort column exists.**
- Query filters are typed FastAPI parameters (int, str, enum), so invalid input is refused with `422` before any query.
- **Informational:** historical Alembic migrations use f-strings with table names taken from code constants, not input. They are not exploitable.
- Injection payloads were sent to the status filter, approval `school_id`, sign-in identifiers and username availability. Responses were 422, 401/429 or a normal "not available", with no 500 and no data.

### 6.2 Privilege boundaries (unchanged)

| Account | Use | Notes |
|---|---|---|
| App | Runtime API | DML on application tables only; no DDL; no access to authority-protected tables beyond what is granted |
| Authority | Privileged identity/authority operations | Separate credentials and narrow grants |
| Migrator | Alembic only | DDL; never used by the running API |

Verified by the existing `tests/test_db_privileges.py`. **No grant was broadened.**

### 6.3 Required rules for new code

1. Use the SQLAlchemy expression language or bound parameters only. Never format user input into SQL, including through `text()`.
2. Sorting: map a client sort key to a column through an explicit allow-list dictionary. Unknown keys → 422.
3. Pagination limits must be bounded.
4. Run the full suite only on disposable databases (`infrastructure/verify-environment.ps1`).

---

## 7. Tenant, school and platform isolation (SEC-DATA-001)

### 7.1 Verified (two Trusts, two schools each, synthetic data)

| Requirement | Result |
|---|---|
| A Trustee cannot read or change another Trust | 404, identical to a nonexistent ID (non-disclosure) |
| A Principal cannot reach an unauthorized school | Only the assigned school is visible |
| A school-scoped user cannot gain Trust-wide privileges | Cannot assign roles, create roles, rename the Trust or create schools (403/404) |
| An account without platform authority cannot use Platform Administration | Refused |
| A Platform Operator gets no unrestricted customer access | Refused without a grant; a grant opens only its organization and action |
| Invalid, expired, not-yet-valid or revoked support grants give nothing | Refused; a malformed grant header → 422 |
| Revoked role assignments and suspended memberships are enforced immediately | Refused on the next request |

Service-level coverage already exists in `test_org_isolation.py`, `test_org_boundaries.py`, `test_access_support.py`, `test_access_platform.py` and `test_school_permissions.py`. The new tests prove the same over HTTP.

**Informational finding:** assigning the Super Administrator role through the ordinary role-assignment route returns `409 CONFLICT` ("must use the super-admins workflow") before the permission check. It reveals nothing outside the caller's own Trust and does not grant anything, but an attempt by an unauthorized caller gets 409 rather than 403. **Fixed in PRIVACY-LEGAL-001-BE (11 December 2026):** the permission is checked first (403 for unauthorized callers, 409 only for authorized administrators); negative tests added.

### 7.2 Mandatory requirements for future modules (Admissions, Students, Fees and later)

Documented requirements only. **Not implemented by this activity.**

1. Every table holding customer data carries `organization_id`. School-level data also carries `school_id`, with composite foreign keys to the school.
2. Every read and write goes through the authorization context (`access.require` / `access.school_filter`). **No route queries customer data without it.**
3. A record outside the caller's scope answers exactly like a nonexistent record (404). Never 403 with details.
4. List endpoints filter by the caller's authorized schools in the query, not after loading.
5. Platform operators reach customer data only through a valid, scoped, expiring support grant. Every such access is audited and visible to the customer.
6. Student and guardian personal data never appears in logs, error messages, URLs or query strings.
7. New public unauthenticated mutations need a recorded bot-check decision (structural test) plus CSRF and rate limits.
8. New mutations need CSRF and idempotency where retries could duplicate (admissions, receipts, penalties).
9. Each new module adds cross-tenant and cross-school HTTP isolation tests of the same shape as `test_security_foundation_001.py`.
10. Exports and documents (PDF) apply the same scope checks and carry no data beyond the caller's scope.

---

## 8. Dependency and secret scanning

All scans ran locally. No source code was uploaded anywhere, no paid tool was used, and no dependency was upgraded.

| Scan | Tool | Result (11 December 2026) |
|---|---|---|
| Python dependencies (237 locked packages) | `pip-audit` 2.10.1 (via `uvx`, PyPI advisory data) | No known vulnerabilities |
| JavaScript dependencies | `pnpm audit` (full and `--prod`) | No known vulnerabilities |
| Secrets in tracked and untracked files | Pattern scan (private keys, cloud keys, tokens, passwords, connection strings, Turnstile secrets) | Only `.env.*.example` placeholders and synthetic test values |
| Secrets in Git history | Same patterns over `git log -p` | Clean |

Recommended repeat: before each release and in hosted CI, once it is established. That is **PROPOSED**, not configured; hosted CI changes were out of scope.

---

## 9. Future production Cloudflare controls (§7 of the assignment — documentation only)

**No production Cloudflare configuration, DNS change, tunnel, hosting commitment or paid subscription is authorized or was made.** The following is the intended posture for a later, separately authorized production activity. It is **PROPOSED**.

| Control | Purpose | Notes |
|---|---|---|
| DDoS protection | Absorb volumetric L3/4/7 attacks | Included with Cloudflare proxying (free tier) |
| WAF managed rules | Block common exploit patterns (SQLi, XSS, known CVEs) | The managed ruleset may need a paid plan; decision pending |
| Edge rate limiting | Shed abusive traffic before it reaches the origin | A coarse first line only. **The application rate limits stay authoritative.** |
| Bot management | Broader bot scoring | Optional; Turnstile covers the specific public operations |
| HTTPS | TLS at the edge, **Full (strict)** to the origin; HSTS from the application | Add `includeSubDomains`/`preload` only after the domain is approved and all subdomains are on HTTPS |
| Origin protection | The origin accepts traffic only from Cloudflare | Preferably **Cloudflare Tunnel** (no open inbound port), or firewall allow-lists of Cloudflare IP ranges plus authenticated origin pulls. Configure `SCHOOL_ERP_TRUSTED_PROXIES` so client IPs come only from the trusted proxy. |
| Production Turnstile | Managed-mode widget restricted to the production hostname(s) | Secret in the server secret store; `SCHOOL_ERP_TURNSTILE_MODE=enforce`; expected hostnames set |

**Turnstile is not WAF or DDoS protection.** Turnstile proves that a human-capable browser produced a request for one specific operation. It does nothing for volumetric attacks, exploit payloads or authenticated abuse. WAF, DDoS protection and edge rate limiting are separate controls.

**Cloudflare PQC proof of concept:** its findings are preserved unchanged in [CLOUDFLARE-PQC-POC-REPORT.md](CLOUDFLARE-PQC-POC-REPORT.md). This activity did not re-run or alter them.

---

## 10. Privacy disclosures required (for LEGAL-001 / PRIVACY-001)

These are **requirements to be addressed** by the privacy and legal activities. This activity wrote no policy text.

- Turnstile runs Cloudflare's script in the user's browser on the sign-in, registration and password-recovery screens. It processes:
  - browser and device signals and interaction telemetry;
  - the IP address, which the API also sends to Siteverify as `remoteip`.
- Cloudflare acts as a processor/sub-processor. It must be listed in the privacy notice and sub-processor register, with its purpose (fraud and abuse prevention), data categories, cross-border transfer position and retention as Cloudflare publishes them.
- Assess the lawful basis under the DPDP Act 2023 (legitimate use / security purpose) and record it.
- Users who fail or cannot complete the check need a support path. Accessibility must be confirmed with Cloudflare's accessibility statement.
- The application stores no Turnstile token beyond a 5-minute hash for replay protection, and logs no IP address or token.

---

## 11. Known limitations and open items

| Item | Type | Notes |
|---|---|---|
| CSP `'unsafe-inline'` for scripts and styles | Documented exception | See §3.3 |
| `next.config` headers are fixed at build time | Limitation | `SCHOOL_ERP_HTTPS_ONLY` must be set when the production image is built |
| HSTS without `includeSubDomains`/`preload` | Deferred | Needs the approved production domain |
| `409` before authorization on the Super Admin assignment attempt | Informational | §7.1 |
| `/auth/invitations/check` and username availability not challenged | Accepted design | Rate limited; reasons in §2.3 |
| `create_app(turnstile_config=…, turnstile_transport=…)` | Test seam | Production reads only the environment |
| No production Turnstile widget, secret or hostname | Deferred | Production activity |
| Siteverify is reached directly from the API host | Deployment requirement | Outbound HTTPS to `challenges.cloudflare.com` must be allowed in production |
| Hosted CI does not yet run these tests | Deferred | Hosted CI qualification |
| Full regression of the final source | Deferred (Product Owner, 11 December 2026) | Next consolidated acceptance milestone; focused evidence in §12 |

---

## 12. Verification evidence

| Check | Result | Run | Source state |
|---|---|---|---|
| Full backend suite (disposable MariaDB) | `1,333` passed / 0 failed / 0 skipped | `school-erp-verify-d34b3b00` | Before the replay-guard test-key change |
| Focused backend: Turnstile, auth flows, rate limits, structural guard, isolation, support grants, platform access, DB privileges | `844` passed / 0 failed / 0 skipped | `school-erp-verify-613654cb` | **Final** |
| Real Cloudflare Siteverify (opt-in) | `3/3` | local | Before the change; unaffected (no replay guard in these tests) |
| Browser with the real Turnstile widget (`-Turnstile`) | `23/23` | `school-erp-verify-e2e-81e2b023` | **Final** |
| Vitest / `tsc` / ESLint / `next build` | `320/320` / clean / clean / passed | local | Final (no application frontend source changed afterwards) |
| `pip-audit`, `pnpm audit`, secret scans | No findings | local | — |

**A full regression of the final source has not been run.** By Product Owner direction (11 December 2026), it is deferred to the next consolidated acceptance milestone. Details and superseded runs: [completed-work/MILESTONE-REGISTER.md](completed-work/MILESTONE-REGISTER.md) under `SECURITY-FOUNDATION-001`.

---

## 13. Authority Alignment & Workspace Security (`AUTHORITY-ALIGNMENT-001`, `R1`/`R2`, `INDEPENDENT-AUTHORITY-REMEDIATION-001`, `R1`/`R2`)

- **Workspace context enforcement (`WorkspaceContext`, `0026`/`0027`):**
  - Multi-School users (`>= 2` active `SCHOOL` scopes) and `CHOICE` users (`>= 1` `SCHOOL` + `>= 1` `TENANT` scope) must send a server-issued `X-Workspace-Context` token (`POST /auth/workspaces/select`); omitting it returns `403 WORKSPACE_CONTEXT_REQUIRED`.
  - Context tokens are SHA-256 hashed, capped at `32` active contexts per session, bound to `(user_id, session_id)` at the DB level (`fk_workspace_context_user_session` in activated `0027`), validated against active `AuthSession`, active `OrganizationMembership`, active `Organization`, and `expires_at > now`, and revoked on logout, `revoke_session`, `revoke_all_user_sessions`, and `expire_authentication_artifacts`. Invalid/expired/revoked tokens never fall back to broader authority.
  - A `TENANT` context sets `AuthContext.tenant_only = True` (preventing implicit School data access); a `SCHOOL` context constrains `Access` to that `school_id` (`tenant` cleared).
- **Approval & support-grant isolation (`F-01`):** All approval (`/approvals*`) and support-grant (`/support-grants*`) HTTP endpoints enforce `require_active_tenant_user`; `_visible_to`, `get_approval_request`, and `cancel_approval_request` constrain requester visibility to the active workspace scope.
- **Campus delegation & concurrency safeguards (`F-04`, `F-05`):** `grant_campus_administrator` requires `durable_access` (`campus.manage` or `campus.manage_shared`), refuses self-grants (`SELF_ASSIGNMENT`), and `list_campus_administrators_for_user` requires `campus.manage`/`campus.manage_shared` (never `campus.view` alone). `assign_campus` locks `Campus` `FOR UPDATE` before `School`, preventing concurrent cross-School bypasses, and refuses assigning an invisible/unassociated Campus without `campus.manage_shared` or organization-wide authority.
- **Database integrity (`0027` activated on `school_erp_dev`):** `school_erp_dev` is at `0027` (`0027_workspace_context_integrity.py`, activated 15 December 2026 under `INDEPENDENT-AUTHORITY-REMEDIATION-001-R2`), adding `uq_auth_session_user_id`, `fk_workspace_context_user_session`, and `ix_workspace_context_status_expires`. School-owned role assignment scope is enforced at the application layer in `authz/service.py` (`assign_role`) and `members.py` (`invite_member_for_user` / `accept_invitation`) — not at the DB level — because a MariaDB FK cannot express polymorphic `TENANT`-role-at-`SCHOOL`-scope without redundant columns; all future assignment mutation paths must use these established authorization safeguards.
- **Remaining Frontend integration dependencies & agent governance:** Single-scope no-header compatibility remains only until Claude Code's consolidated Frontend pass (`web/` + `web/tests/contract/openapi.json` sync). Under the 15 December 2026 operating model (`AGENTS.md`), Antigravity owns Database/Backend/migrations/infrastructure and Claude Code owns Frontend/browser/responsive/a11y/independent assessments, under the zero-known-defect closure policy (`ENGINEERING-STANDARDS.md` §6).

## 14. Security requirements for the expanded Foundation scope (`PRODUCT-SCOPE-REVISION-001`, 15 December 2026)

**Status (16 December 2026):** these are requirements. `SCH-021`–`SCH-035` are now implemented and applied to the development database (16 December, ahead of acceptance); a requirement-by-requirement evidence matrix has **not** been compiled and the production arrangements (storage, scanner, retention) are not selected, so this section still claims no control as qualified. `TRUST-015`–`TRUST-019` are not started. The requirements apply to `SCH-021`–`SCH-035` and `TRUST-015`–`TRUST-019` ([PRODUCT-SCOPE.md](PRODUCT-SCOPE.md#foundation-mvp-scope--revised-15-december-2026-product-scope-revision-001)). Each implementation assignment must show focused evidence for the requirements it touches.

**Ownership and isolation**
- Every record carries its organization, and its School where School-owned, with tenant-aware composite keys.
- School routes go through `require_active_tenant_user` and honour `X-Workspace-Context` (see §13). No route builds its own context.
- Campus and facility writes follow shared-Campus authority (`campus.manage_shared` or an active `CampusAdministrator`).
- Inactive Schools are `.view`-only.

**Permissions**
- New capabilities get explicit permissions.
- New permissions are never added automatically to existing custom roles or ordinary QA accounts. Default treatment for the Principal role is pending decision `G-4`.
- Delegation ceilings and durable-authority checks apply as they do today.
- `school_principal.manage` remains reserved.

**Institutional appointments**
- Trustee, governing body and committee records never grant, change or imply application roles, permissions or governing-Principal status.
- Appointment changes are audited separately from authorization changes.

**Documents**
- Private storage outside the web root and outside MariaDB (`004-E-02`).
- Backend authorization is checked again on every download. No public or guessable links.
- Integrity hash recorded; MIME type and size allowlists enforced (limits pending `G-2`); malware-scanning arrangement pending `G-2`.
- Retention classification recorded. Retention schedules are pending (`OPS-008`).
- Platform support grants never expose document bytes unless separately approved.

**Branding assets**
- Uploaded logos are treated as untrusted files.
- SVG or active content is not rendered unsanitized.
- Colour customization must not break approved contrast and accessibility rules (`G-3`).

**Numbering**
- Allocation is concurrency-safe and unique within its scope.
- Issued numbers are never reused (`004-A-05`).
- Issuance is audited.

**Import and export**
- Imports apply through service-layer validation and authorization only, never by inserting directly into the database.
- Imports are idempotent (keyed on the source hash).
- Row errors do not expose data from other tenants.
- Exports are permission-aware and neutralise spreadsheet formula injection.
- Upload limits follow `G-2`.

**Personal data**
- Governance records hold only necessary names, designations and limited contact details.
- No individual government identification numbers (pending field-level approval, `G-5`).

**Readiness**
- Each readiness check is shown only to users holding that area's view permission.
- Readiness reveals nothing about other Schools.

**Audit**
- Every change of institutional, document, branding, numbering, configuration, facility and capacity data is recorded through the existing tenant audit framework.

## 15. Authorization clock and administrator protection (16 December 2026, `0035`)

**Status:** implemented and verified on disposable MariaDB; design approved by the Product Owner; activated on `school_erp_dev`; **not accepted or production qualified.**

**Problem.** Assignment periods were judged by the database clock. A backward step refused new grants, or revived ended ones.

**Design**
- A time source gives a time with a known error: `chrony` in production (strict environments refuse anything else), a forward-only `development` source elsewhere. Between readings the process counts on a monotonic clock.
- One `authorization_clock` row holds two marks that only rise (`started_through`, `ended_through`), enforced by triggers; runtime accounts may only raise them.
- Without a verified time, time-limited assignments are not honoured; open-ended ones that had started are, so administrators keep access. Health reports `degraded`; writes needing verified time return `TIME_UNVERIFIED` (409).
- **Restore protection:** a verified time is already past expired grants; each instance keeps the marks in memory and in a witness file outside the database and raises them again; `clock_admin recover` records lapsed assignments as revoked.

**Corrections after independent assessment**
- Witness writes are locked across threads and processes, merge the file before writing and use unique temporary files. A failed write keeps the marks but suspends time-limited assignments until written. Before the fix, 16 threads produced 106 write errors.
- The last-administrator guard and suspension checks refuse (`TIME_UNVERIFIED`) when the state is unknown, or when only time-limited administrators exist and time is unverified.

**Limitations**
- The `chrony` provider was tested only against constructed output; three NTS sources are not checked by the code.
- A clock step while the application is down, in development mode, can honour a grant that expired during the outage.
- `recover` is manual. A restore also undoes later revocations.
- Platform support grants still use the database clock. A confidently wrong source or a database administrator is outside the protection.

**Related boundary corrections (`SCH-015`, same day):** bulk catalogue/template routes require School read access; document-link lists return `404` for another School's parent; support contexts refuse School scoping.
