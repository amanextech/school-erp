# VEENAKSHARA — Current Project Status

**Last Updated:** 2026-12-12 (`PRIVACY-001-FE-03-FE-04`: FE-03 registration legal acknowledgement + signed-in legal status banner, FE-04 `/account/privacy` consent & data-rights + `/trusts/[trustId]/privacy-requests` handler queue, and `openapi.json` contract synchronization implemented and focused-verified by Antigravity, pending Product Owner acceptance; `EOD-CHECKPOINT-004` / `GOV-002` baseline `1cd7a031`). Previously 2026-12-11 (`EOD-CHECKPOINT-004`).

This is the single authoritative status entry point. "Implemented" describes code; "verified" describes executed tests; "accepted" describes Product Owner acceptance. They are not interchangeable.

---

## A. Current Project Snapshot

| Field | Value |
|---|---|
| **Product** | **VEENAKSHARA** (वीणाक्षर; Gujarati વીણાક્ષર) — School Management ERP, AMANEX Tech Services LLP. Identity rules: [BRAND-GUIDELINES.md](../BRAND-GUIDELINES.md). Technical identifiers (repository, packages, API paths, databases) keep their "School ERP" names. |
| **Release 1 scope** | Admissions, Student Management and Student Fee Management, plus the shared Authentication, Trust, School and Platform foundations ([PRODUCT-SCOPE.md](../PRODUCT-SCOPE.md)). |
| **Long-term catalogue** | Approved Master Product Module Catalogue — 4 core foundation modules, 18 business modules in 5 business catalogues, 1 internal Platform Administration module (23 modules), 15 shared capabilities, 3 application interfaces. Authoritative list only in [PRODUCT-SCOPE.md](../PRODUCT-SCOPE.md#master-product-module-catalogue--approved-10-december-2026). Catalogue inclusion is not implementation authorization. |
| **Current development priority** | 1. Security Foundation — **ACCEPTED** (development scope). 2. GOV-001 — **COMPLETED**. 3. **LEGAL-001 and PRIVACY-001** — backend and database **ACCEPTED** (PRIVACY-LEGAL-001-BE, development scope); frontend pending Antigravity; legal review, publication and enforcement pending. 4. DASHBOARD-001. 5. QA-SETUP-001. 6. DASHBOARD-002. 7. FOUNDATION-ACCEPTANCE. 8. School Foundation. 9. Broader Platform Administration. 10. Admissions, Student Management and Student Fees. Each needs its own task authorization. |
| **Technology stack** | Python `3.13.18`, FastAPI `0.165.2`, SQLAlchemy, Alembic; Next.js `16.5.0`, React `19.3.1`, TypeScript `5.9.3`; MariaDB `11.8.10` (Docker); `uv` + `pnpm`; Playwright `1.65.2` with installed Microsoft Edge for browser acceptance. |
| **Repository** | `D:\School-ERP`, branch `main`. SECURITY-FOUNDATION-001, GOV-001, PRIVACY-LEGAL-001-BE and DB-MIGRATION-002 are committed in the `GIT-CHECKPOINT-003` consolidated commit (parent `a9bc5a5`) and pushed to `origin/main`; see `git log` for its hash. |
| **Alembic migration head** | `0021` (`0021_legal_and_privacy_foundation`, PRIVACY-LEGAL-001-BE) — verified on disposable infrastructure and applied to persistent `school_erp_dev` (`DB-MIGRATION-002`). |
| **Persistent `school_erp_dev`** | Revision `0021`, `44` tables, `19` `permission` rows, `alembic check` clean (`DB-MIGRATION-002`, 11 December 2026). Verified pre- and post-migration backups in `%LOCALAPPDATA%\SchoolERP\backups\DB-MIGRATION-002\`. **Demonstration legal documents published (`LEGAL-DEMO-001`, 2026-12-11):** 7 public documents, version `1.0-demo`, enforcement off ([PRIVACY-AND-DATA-PROTECTION.md](../PRIVACY-AND-DATA-PROTECTION.md) §11). **`PLATFORM-ACCOUNT-001` / `QA-SETUP-001` (2026-12-11, authorized):** after a verified backup (`backups\PLATFORM-ACCOUNT-001\`), 5 synthetic development identities (Platform Owner, Legal Editor, Legal Publisher, QA Trustee, QA Principal), VEENAKSHARA QA Education Trust and VEENAKSHARA QA School were provisioned through the CLI and APIs; no student, guardian, admission, fee, legal acceptance or consent records ([PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md) §J). Repository head and persistent `school_erp_dev` are aligned at `0021`. Legacy `school_erp_test` grants restored to their pre-migration baseline. |
| **Legacy `school_erp_test`** | Revision `0019`, `38` tables (`INC-001` historical state); untouched; retirement deferred. |

## B. Latest Verification Evidence

| Layer | Result | Run | Activity | Notes |
|---|---|---|---|---|
| Backend (full suite, disposable MariaDB) | **`1,242` passed / `0` failed / `0` skipped**; `0020 (head)`; `alembic check` clean; backup/restore/compare, damaged-backup rejection and restart drills verified | `school-erp-verify-da71a059` | `FOUNDATION-CLOSURE-002-ACCEPT` | Latest backend evidence. Not re-run for `BRAND-001` (no backend change). |
| Frontend | `tsc` 0 errors; ESLint 0 problems; Vitest **`305/305`**; `next build` passed | local | `BRAND-001` | Includes 13 brand tests. |
| Browser (Playwright + Edge, disposable full stack) | **`18/18`** passed (8 auth, 6 Trust, 3 brand, 1 mobile); 1440/1280/768/390/375 px verified | `school-erp-verify-e2e-b580895d` | `BRAND-001` | Environment removed after the run. Earlier: `15/15`, run `d3ae30e9` (`FOUNDATION-CLOSURE-002`). |
| Security (`SECURITY-FOUNDATION-001`, 2026-12-11) | Focused backend **`844` passed / 0 / 0** on the final source; browser **`23/23`** with the real Turnstile widget (test keys); full backend **`1,333` passed** before the last Turnstile change; Vitest **`320/320`**; dependency and secret scans clean | `school-erp-verify-613654cb`, `school-erp-verify-e2e-81e2b023`, `school-erp-verify-d34b3b00` | `SECURITY-FOUNDATION-001` | **Full regression of the final source deferred** (Product Owner) to the next consolidated acceptance milestone. Details: [APPLICATION-SECURITY.md](../APPLICATION-SECURITY.md) §12. |
| Legal and privacy (`PRIVACY-LEGAL-001-BE`, 2026-12-11) | Focused backend only: focused disposable runs: `school-erp-verify-2d5ce6e4` (9 files, `903` passed / `4` failed — 2 product defects and 2 outdated count assertions, all corrected) then `school-erp-verify-c733b48a` (the 4 affected files on the final source, `102` passed / `0` failed / `0` skipped; `0021 (head)`, `alembic check` clean, `82` table grants, backup/restore and restart drills VERIFIED); `112` no-database unit/structural tests passed; no error-123 lines | disposable | `PRIVACY-LEGAL-001-BE` | Full regression not run (not authorized). |
| Role-based workspaces (`DASHBOARD-001-UI`, 2026-12-11) | Focused frontend: `tsc` 0 errors; ESLint 0 errors; focused Vitest **`114/114`** (`dashboard-workspaces.test.tsx` 6 + `legal-foundation.test.tsx` 9 + `auth-journeys.test.tsx` 34 + `design-system.test.ts` 65); `next build` passed (42 routes); targeted Playwright + Edge with **`-Turnstile`** **`1/1`** (`e2e/dashboard-workspaces.spec.ts`, desktop 1280×860 & mobile 375×812) | `school-erp-verify-e2e-151b6b72` | `DASHBOARD-001-UI` | Full Vitest/Playwright regression not run (`GOV-001`). Environment removed after run. |
| Two sign-in entry points (`AUTH-ROUTING-001-R2`, 2026-12-11) | `tsc` 0; ESLint 0; focused Vitest **`113/113`**; dev-server browser: insight reproduced with old layout and absent with fix on `/platform`, `/`, `/dashboard`, `/login`; disposable `-Turnstile` Playwright `dashboard-workspaces.spec.ts` **`1/1` passed** after a test-locator correction (hidden retained page matched the sign-out text; see register) | `school-erp-verify-e2e-7a939e86` | `AUTH-ROUTING-001-R2` | Full regression not run (`GOV-001`); other e2e specs updated, not run. |
| Pre-commit health (`PRE-COMMIT-HEALTH-001`, 2026-12-11) | Backend (disposable) **`36`** + **`9`** passed (REL-001 concurrency 72/72 after fix vs 28/72 before; session lifecycle; query budgets); `tsc` 0; ESLint 0; Vitest **`86/86`** (9 files) | disposable `verify-environment.ps1`; development backend `:8000` | `PRE-COMMIT-HEALTH-001` | Group C `500` not reproduced; RISK-002 open; backlog H-01–H-08 awaits decisions. |
| Platform operations (`GROUP-C-PLATFORM-OPERATIONS-001`, 2026-12-11) | Backend (disposable) **`19/19`** (`test_platform_operations_001` 7 new, `test_route_security_structural`, `test_platform_account_001`); `tsc` 0; ESLint 0; Vitest **`28/28`** (`platform-admin`) | disposable `verify-environment.ps1`; synthetic mock API | `GROUP-C-PLATFORM-OPERATIONS-001` | Browser walkthrough on `:8000` done (QA Trust, QA School, Amit Kadia shown); intermittent `/auth/me` `409`/`500` under concurrency observed (RISK-002); school lifecycle, operator invitation UI, support requests, registration fields deferred. |
| Privacy & legal frontend (`PRIVACY-001-FE-03-FE-04`, 2026-12-12) | Focused frontend: `tsc` 0 errors; ESLint 0 errors; focused Vitest **`148/148`** (`api-contract.test.ts` 99 + `privacy-fe03-fe04.test.tsx` 5 + `auth-journeys.test.tsx` 44); `next build` passed (55 routes); targeted Playwright + Edge with **`-Turnstile`** **`1/1`** (`e2e/privacy-fe03-fe04.spec.ts`, desktop 1280×860 & mobile 375×812) | `school-erp-verify-e2e-863152de` | `PRIVACY-001-FE-03-FE-04` | Full Vitest/Playwright regression not run (`GOV-002`). Environment removed after run. |
| Sign-out, legal pages and owner legal authority (`GROUP-B-LEGAL-AND-UX-001`, 2026-12-11) | Backend (disposable) **`57/57`** (`test_privacy_legal_001`, `_unit`, `test_platform_account_001`; includes new owner draft/publish test); `tsc` 0; ESLint 0; Vitest **`119/119`** (7 files); mock-API production build: seven legal pages, return navigation, sign-out once at both entries, owner draft → review → publish | disposable `verify-environment.ps1` (removed); synthetic mock API | `GROUP-B-LEGAL-AND-UX-001` | Playwright `group-b` failed 3× in test 1 (owner sign-in never completed in the harness; cause not established; stopped per `GOV-001`); operator display names still blocked by data; user's backend `:8000` restart unverified. |
| Platform UI corrections and single-step sign-in (`GROUP-A-UI-FIX-001`, 2026-12-11) | `tsc` 0; ESLint 0; Vitest `platform-admin` **`21/21`**, `auth-journeys` + related **`114/114`**, `bot-check` **`9/9`**; Playwright `platform-login` **`3/3`** with Turnstile enforced (test keys); 13-page walkthrough (typography, Back targets, wizard leave guard) | disposable `school-erp-verify-e2e-3eb9f5a2` (removed); synthetic mock API | `GROUP-A-UI-FIX-001` | Other Playwright specs with changed sign-in steps updated but not run; user's backend `:8000` not restarted (Turnstile enforcement there inactive until restart); operator display names blocked by data. |
| Platform Administration UI (`PLATFORM-ADMIN-UI-013`, 2026-12-11) | `tsc` 0; ESLint 0; Vitest **`16/16`** (+ related **`107/107`**); `next build` passed; 13-page visual walkthrough on a production build with the synthetic mock API (1440, 1280, 1024, 768, 375); dev-server check: no Next.js Insight | synthetic mock API (no database) | `PLATFORM-ADMIN-UI-013` | Playwright and full regression not run (`GOV-001`); not checked against the real backend. |
| Hosted CI (GitHub Actions) | **Not established** | — | — | Fast/Full CI have not yet qualified the foundation; record results only from actual hosted runs. |

## C. Workstream Status

| Workstream | Implementation | Verification | Acceptance | Outstanding | Detail |
|---|---|---|---|---|---|
| **Infrastructure & Database** | IMPLEMENTED | VERIFIED FOR TESTED SCOPE (disposable) | Accepted for defined milestones | Hosted CI qualification; legacy `school_erp_test` retirement; startup schema check; production hosting/storage | [INFRASTRUCTURE-AND-DATABASE.md](INFRASTRUCTURE-AND-DATABASE.md) |
| **Authentication** | IMPLEMENTED for foundation scope | VERIFIED FOR TESTED SCOPE (integration + browser) | **ACCEPTED** (development scope) | Production email/SMS providers not selected (OTP/recovery work only with dev/test capture adapters); no approved IdP contract | [AUTHENTICATION.md](AUTHENTICATION.md) |
| **Trust Foundation** | IMPLEMENTED (core) | VERIFIED FOR TESTED SCOPE (full browser journey) | **ACCEPTED** (development scope) | No production approval policies registered; support grants honoured over HTTP only on `GET /organizations/{id}`; sole-admin recovery execution not built | [TRUST-FOUNDATION.md](TRUST-FOUNDATION.md) |
| **School Foundation** | PARTIALLY IMPLEMENTED (school/campus identity, onboarding, school scope) | PARTIALLY VERIFIED | Existing onboarding and school scope accepted with `FOUNDATION-CLOSURE-002` | **Priority 8** (after the foundation acceptance sequence): academic years, levels/departments, classes, sections, streams, board templates, progression, authorized school selection | [SCHOOL-FOUNDATION.md](SCHOOL-FOUNDATION.md) |
| **Platform Administration** | PARTIALLY IMPLEMENTED (operators, roles, owner activation, organization lifecycle) | VERIFIED FOR TESTED SCOPE | Owner activation and operator gate **ACCEPTED**; `activate-operator` and development identities (`PLATFORM-ACCOUNT-001`, `QA-SETUP-001`) **ACCEPTED** (2026-12-11) | Platform Administration UI built (`PLATFORM-ADMIN-UI-013`, pending acceptance) but backend read APIs missing (registry, operators, audit, support console, school lifecycle); operator administration, expanded support workflows, catalogue/package/subscription/entitlement management; real (production) owner not provisioned | [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md) |
| **Product identity (`BRAND-001`)** | IMPLEMENTED | VERIFIED (Vitest + browser) | **ACCEPTED** (Product Owner visual review) | Trademark, domain and tagline pending; minor visual limitations recorded | [BRAND-GUIDELINES.md](../BRAND-GUIDELINES.md) |
| **Application security (`SECURITY-FOUNDATION-001`)** | IMPLEMENTED (Turnstile on public auth operations; security headers and CSP; isolation tests; future-module requirements documented) | VERIFIED FOR TESTED SCOPE (focused + browser on final source; full regression deferred) | **ACCEPTED** (development scope, 11 December 2026) | Deferred full regression of the final source; `409`-before-permission-check fixed in `PRIVACY-LEGAL-001-BE`; CSP `'unsafe-inline'` (acknowledged residual risk); production Turnstile widget/secret; production Cloudflare edge controls; Turnstile privacy disclosure drafted, legal review pending | [APPLICATION-SECURITY.md](../APPLICATION-SECURITY.md) |
| **Legal and privacy (`LEGAL-001`, `PRIVACY-001`)** | Backend IMPLEMENTED (document registry, notices and acceptance, consent, data-rights and grievance requests, migration `0021`); frontend **FE-01 / FE-01-R1 / FE-02 IMPLEMENTED** (refined legal footer, legal page layout, safe Markdown renderer, 7 `/legal/[slug]` routes); FE-03–FE-04 NOT STARTED (Antigravity) | Backend VERIFIED FOR TESTED SCOPE (focused, disposable); FE-01-R1 & FE-02 VERIFIED (focused Vitest + targeted Playwright) | Backend and database **ACCEPTED** (development scope, 2026-12-11); FE-01-R1 & FE-02 **pending Product Owner acceptance**; no legal text approved or published | Frontend FE-03–FE-04 and OpenAPI snapshot synchronization (deferred to FE-04); legal review; publication; production activation; not a compliance claim | [PRIVACY-AND-DATA-PROTECTION.md](../PRIVACY-AND-DATA-PROTECTION.md) |
| **Admissions (MOD-01)** | NOT STARTED | NOT TESTED | — | Planned on `feature/admissions` after the foundation baseline | [IMPLEMENTATION-ROADMAP.md](../IMPLEMENTATION-ROADMAP.md) |
| **Student Management (MOD-02)** | NOT STARTED | NOT TESTED | — | Planned on `feature/students` | [IMPLEMENTATION-ROADMAP.md](../IMPLEMENTATION-ROADMAP.md) |
| **Student Fees (MOD-03)** | NOT STARTED | NOT TESTED | — | Planned on `feature/fees` | [IMPLEMENTATION-ROADMAP.md](../IMPLEMENTATION-ROADMAP.md) |
| **Shared Platform & Release** | PARTIALLY IMPLEMENTED | NOT ESTABLISHED (hosted CI) | — | Cloudflare PQC POC passed 4 gates separately; production hosting, storage, messaging, payments and DPDP qualification pending | [CLOUDFLARE-PQC-POC-REPORT.md](../CLOUDFLARE-PQC-POC-REPORT.md) |

## D. Completed and Accepted Milestones

- **Checkpoints 001–004:** local development and Git baseline, Fast/Full CI workflow definitions, 102 historical approved decisions (later approved records: see [ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md)).
- **Auth & Trust foundations (`AUTH-001`–`021`, `TRUST-001`–`014`):** identity, Argon2id, sessions, CSRF, rate limiting, Trust/School/Campus/Role/Support-grant/Approval foundations, Next.js design system and UI.
- **`FOUNDATION-RCA-002`:** fail-closed disposable database guards. **`DB-MIGRATION-001`:** verified backup and controlled `school_erp_dev` upgrade `0005` → `0020`. **`DB-MIGRATION-002`:** verified backups and controlled upgrade `0020` → `0021`.
- **`FOUNDATION-CLOSURE-002` — ACCEPTED (development scope, 10 December 2026):** `AUTH-CLOSURE-001` unified password sign-in; `AUTH-CLOSURE-002` capture-only dev/test delivery; `AUTH-CLOSURE-003` real-browser auth acceptance; `OWNER-ACTIVATION-001` CLI owner activation, verified-email gate and session revocation; `TRUST-ACCEPTANCE-001` full Trust journey in the browser.
- **`FOUNDATION-CLOSURE-002-ACCEPT` — ACCEPTED:** verified-email requirement for every platform operator regardless of authentication method; external identity-provider claims fail closed.
- **Master Product Module Catalogue — approved 10 December 2026** and aligned in the principal documents.
- **`DOC-KNOWLEDGE-001`:** permanent engineering knowledge base (`docs/completed-work/`).
- **`BRAND-001` — ACCEPTED (10 December 2026):** VEENAKSHARA identity across the web application, metadata and documentation.
- **`SECURITY-FOUNDATION-001` — ACCEPTED (development scope, 11 December 2026):**
  - Cloudflare Turnstile on public authentication operations, verified server-side.
  - API and page security headers with an enforced CSP.
  - HTTP tenant, school and platform isolation tests.
  - Future-module security requirements documented.
  - Evidence: full backend `1,333`/0/0 (`school-erp-verify-d34b3b00`); focused backend `844`/0/0 (`school-erp-verify-613654cb`); browser `23/23` (`school-erp-verify-e2e-81e2b023`); Vitest `320/320`; real Siteverify `3/3`; `tsc`, ESLint and `next build` passed.
  - The full backend regression of the exact final source is deferred.
- **`GOV-001` — APPROVED (11 December 2026):**
  - Permanent agent responsibilities: ChatGPT is Solution Architect; Claude handles backend and database; Antigravity handles frontend; the Product Owner approves.
  - Focused-testing policy: full regression runs only with explicit Product Owner authorization.
  - Retry-cycle limit: stop after two failed corrective attempts on the same issue.
  - Recorded in the root [AGENTS.md](../../AGENTS.md).

### Implemented capabilities (accepted development scope)

- **Sign-in and accounts:** username, verified email or verified mobile with password; email and mobile one-time-code sign-in; registration; verified contact management; password recovery; password change with fresh reauthentication; session list, revocation and logout; CSRF protection; invitation acceptance.
- **Delivery:** capture-only email/SMS adapters for development and test only (disabled by default; fail closed elsewhere). **No production email or SMS delivery is operational.**
- **Platform:** explicit operator roles (`PLATFORM_OWNER`, `PLATFORM_SUPPORT`, `PLATFORM_SECURITY`); CLI bootstrap and owner credential activation; mandatory in-app email verification before any platform authority; external identity-provider claims fail closed; sessions revoked on operator deactivation or role revocation.
- **Trust and school:** Trust registration and administration; first Super Administrator appointed by verified-email invitation; standalone-school onboarding; schools and campuses (campus API only); tenant- and school-scoped permissions; support grants (customer-side grant and withdrawal; HTTP enforcement on `GET /organizations/{id}` only); shared approval infrastructure (**no production approval policies registered** — the engine is exercised by test fixtures only).
- **Identity:** VEENAKSHARA full logo on signed-out screens; emblem, product name and authorized institution in the application bar; favicons and metadata; reusable brand components and colour tokens.

## E. Open Technical Risks

From [FOUNDATION-RISKS-AND-INCIDENTS.md](../FOUNDATION-RISKS-AND-INCIDENTS.md); passing runs do not resolve unexplained intermittent failures.

- **`RISK-001`** — OPEN — MONITORING (intermittent sole-admin recovery conflict).
- **`RISK-002-B`** — OPEN — MONITORING (intermittent authorization fixture failures); parent `RISK-002` stays OPEN / MONITORING.
- **`RISK-002-A`** — EXPLAINED — not an active database corruption defect (MariaDB error 123 / SQL 1020 snapshot-isolation contention).
- **`INC-001`** — historical incident record preserved.

## F. Approved Decisions Summary

- Decision register: [ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md) — 102 historical checkpoint records plus 19 later approved records (121 in total).
- Shared MariaDB `11.8.10`, FastAPI + Next.js, one identity/session framework (`ADR-009`, `004-A-01`, `004-B-03`). No authenticator-app TOTP/MFA (`AUTH-SEC-004`).
- Every platform operator needs a platform-verified email; no identity-provider exemption without an approved contract (`FOUNDATION-CLOSURE-002-ACCEPT`).
- Staff-managed Release 1 admissions; no public parent portal (`004-F`). Platform operators hold no tenant memberships; customer-data support needs a time-bounded support grant (`003-B-01`, `004-F-02`).
- Catalogue and commercial direction (`CAT-001`–`007`): one codebase; packages and pricing deferred; Student Management and Student Fee Management are sold together, never separately; Admissions placement and other package combinations undecided.
- Product identity (`BRD-001`): VEENAKSHARA; approved logo not redesigned; technical identifiers not renamed.

## G. Deferred and Pending Items

- **Security (`SECURITY-FOUNDATION-001`, accepted for development):** the deferred full backend regression of its exact final source, at the next authorized consolidated acceptance milestone; the `409`-before-permission-check observation is **fixed** in PRIVACY-LEGAL-001-BE (permission checked first; negative tests added); CSP `'unsafe-inline'` residual risk; a production Turnstile widget (Managed mode), secret and hostnames; production Cloudflare edge controls (DDoS, WAF, edge rate limiting, origin protection or Tunnel); Turnstile privacy disclosure drafted (legal review pending).
- **Legal and privacy (`PRIVACY-LEGAL-001-BE`):** frontend FE-01–FE-04 (Antigravity); qualified legal review and Product Owner approval of texts; legal-basis classification of purposes; retention periods; grievance officer / DPO contact; identity-verified alternative request channel; publication by a Legal Publisher; production enforcement activation; deferred full backend regression of the combined uncommitted source. (Persistent `school_erp_dev` upgraded to `0021` in `DB-MIGRATION-002`.) See [PRIVACY-AND-DATA-PROTECTION.md](../PRIVACY-AND-DATA-PROTECTION.md) §8.
- **Production services:** email and SMS providers; payment provider selection and controlled activation; production storage and hosting; production qualification.
- **Hosted CI qualification** of the committed foundation.
- **Real Platform Owner provisioning** on the persistent environment (procedure: [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md) §J; needs a real email provider there).
- **Legacy `school_erp_test` retirement** (separately controlled activity).
- **Broader Platform Administration:** Control Center, expanded support-access coverage and operator-side UI, subscription lifecycle and entitlement implementation.
- **Commercial:** packages and pricing; trademark registration; domain registration; tagline.
- **Native mobile applications** (APP-02, APP-03).
- **School selector** replacing manual School ID entry, and school-level context in the application bar for schools inside a Trust (School Foundation).

## H. Next Activity

Priority sequence (Product Owner, 11 December 2026): 1. Security Foundation — **ACCEPTED** (development scope). 2. GOV-001 — **COMPLETED**. 3. **LEGAL-001 and PRIVACY-001** — backend and database **ACCEPTED** (PRIVACY-LEGAL-001-BE, development scope); frontend pending Antigravity; legal review, publication and enforcement pending. 4. DASHBOARD-001. 5. QA-SETUP-001. 6. DASHBOARD-002. 7. FOUNDATION-ACCEPTANCE. 8. School Foundation. 9. Broader Platform Administration. 10. Admissions, Student Management and Student Fees.

**Current (Antigravity, 2026-12-12):** `PRIVACY-001-FE-03-FE-04` (registration legal acknowledgement, signed-in legal status banner, `/account/privacy` consent & data-rights, `/trusts/[trustId]/privacy-requests` handler queue, and `openapi.json` sync) implemented and focused-verified on `main` @ `1cd7a031`, pending Product Owner acceptance. **Next:** Product Owner acceptance & legal review of `docs/legal-drafts/`; DASHBOARD-002 when authorized.

## I. Continuation Instructions for New Sessions

1. Read `AGENTS.md`, then this file, then [`ENGINEERING-STANDARDS.md`](../ENGINEERING-STANDARDS.md), then **only** the module document(s) for the assigned task. New to the project: start with [`ANTIGRAVITY-TECHNICAL-HANDOVER-2026-12-11.md`](../ANTIGRAVITY-TECHNICAL-HANDOVER-2026-12-11.md).
2. Do not repeat broad audits already recorded in `docs/completed-work/`; verify only where code changed or evidence conflicts.
3. Never run `pytest` against `school_erp_dev` or `school_erp_test`; use `infrastructure/verify-environment.ps1` (backend) and `infrastructure/e2e-environment.ps1` (browser).
4. Never stage, commit or push without explicit Product Owner authorization for that operation.
4a. Follow the agent responsibilities, the mandatory development workflow and the testing efficiency policy in the root `AGENTS.md` (`GOV-002`, superseding `GOV-001`): focused tests by default; full regression only with explicit Product Owner authorization; stop a retry cycle after two failed corrective attempts.
5. At milestone closure, update the module document, this file and `MILESTONE-REGISTER.md`.
