# VEENAKSHARA — Current Project Status

**Last Updated:** 2026-12-10 (`GIT-CHECKPOINT-002`: knowledge-base reconciliation after Product Owner acceptance of `FOUNDATION-CLOSURE-002`, `FOUNDATION-CLOSURE-002-ACCEPT` and `BRAND-001`; consolidated checkpoint commit on `main`).

This is the single authoritative status entry point. "Implemented" describes code; "verified" describes executed tests; "accepted" describes Product Owner acceptance. They are not interchangeable.

---

## A. Current Project Snapshot

| Field | Value |
|---|---|
| **Product** | **VEENAKSHARA** (वीणाक्षर; Gujarati વીણાક્ષર) — School Management ERP, AMANEX Tech Services LLP. Identity rules: [BRAND-GUIDELINES.md](../BRAND-GUIDELINES.md). Technical identifiers (repository, packages, API paths, databases) keep their "School ERP" names. |
| **Release 1 scope** | Admissions, Student Management and Student Fee Management, plus the shared Authentication, Trust, School and Platform foundations ([PRODUCT-SCOPE.md](../PRODUCT-SCOPE.md)). |
| **Long-term catalogue** | Approved Master Product Module Catalogue — 4 core foundation modules, 18 business modules in 5 business catalogues, 1 internal Platform Administration module (23 modules), 15 shared capabilities, 3 application interfaces. Authoritative list only in [PRODUCT-SCOPE.md](../PRODUCT-SCOPE.md#master-product-module-catalogue--approved-10-december-2026). Catalogue inclusion is not implementation authorization. |
| **Current development priority** | **School Foundation** (academic structure configuration) — next; not started; needs its own task authorization. Then full Platform Administration. |
| **Technology stack** | Python `3.13.18`, FastAPI `0.165.2`, SQLAlchemy, Alembic; Next.js `16.5.0`, React `19.3.1`, TypeScript `5.9.3`; MariaDB `11.8.10` (Docker); `uv` + `pnpm`; Playwright `1.65.2` with installed Microsoft Edge for browser acceptance. |
| **Repository** | `D:\School-ERP`, branch `main`. The accepted foundation, catalogue documentation and branding are committed in the `GIT-CHECKPOINT-002` checkpoint commit (parent `1cb8fcc`); see `git log` for its hash. |
| **Alembic migration head** | `0020` (`0020_invitation_platform_inviter`) — no migration since. |
| **Persistent `school_erp_dev`** | Revision `0020`, `37` tables, `17` `permission` rows, `alembic check` clean (`DB-MIGRATION-001`). Not read or changed since. |
| **Legacy `school_erp_test`** | Revision `0019`, `38` tables (`INC-001` historical state); untouched; retirement deferred. |

## B. Latest Verification Evidence

| Layer | Result | Run | Activity | Notes |
|---|---|---|---|---|
| Backend (full suite, disposable MariaDB) | **`1,242` passed / `0` failed / `0` skipped**; `0020 (head)`; `alembic check` clean; backup/restore/compare, damaged-backup rejection and restart drills verified | `school-erp-verify-da71a059` | `FOUNDATION-CLOSURE-002-ACCEPT` | Latest backend evidence. Not re-run for `BRAND-001` (no backend change). |
| Frontend | `tsc` 0 errors; ESLint 0 problems; Vitest **`305/305`**; `next build` passed | local | `BRAND-001` | Includes 13 brand tests. |
| Browser (Playwright + Edge, disposable full stack) | **`18/18`** passed (8 auth, 6 Trust, 3 brand, 1 mobile); 1440/1280/768/390/375 px verified | `school-erp-verify-e2e-b580895d` | `BRAND-001` | Environment removed after the run. Earlier: `15/15`, run `d3ae30e9` (`FOUNDATION-CLOSURE-002`). |
| Hosted CI (GitHub Actions) | **Not established** | — | — | Fast/Full CI have not yet qualified the foundation; record results only from actual hosted runs. |

## C. Workstream Status

| Workstream | Implementation | Verification | Acceptance | Outstanding | Detail |
|---|---|---|---|---|---|
| **Infrastructure & Database** | IMPLEMENTED | VERIFIED FOR TESTED SCOPE (disposable) | Accepted for defined milestones | Hosted CI qualification; legacy `school_erp_test` retirement; startup schema check; production hosting/storage | [INFRASTRUCTURE-AND-DATABASE.md](INFRASTRUCTURE-AND-DATABASE.md) |
| **Authentication** | IMPLEMENTED for foundation scope | VERIFIED FOR TESTED SCOPE (integration + browser) | **ACCEPTED** (development scope) | Production email/SMS providers not selected (OTP/recovery work only with dev/test capture adapters); no approved IdP contract | [AUTHENTICATION.md](AUTHENTICATION.md) |
| **Trust Foundation** | IMPLEMENTED (core) | VERIFIED FOR TESTED SCOPE (full browser journey) | **ACCEPTED** (development scope) | No production approval policies registered; support grants honoured over HTTP only on `GET /organizations/{id}`; sole-admin recovery execution not built | [TRUST-FOUNDATION.md](TRUST-FOUNDATION.md) |
| **School Foundation** | PARTIALLY IMPLEMENTED (school/campus identity, onboarding, school scope) | PARTIALLY VERIFIED | Existing onboarding and school scope accepted with `FOUNDATION-CLOSURE-002` | **Next priority:** academic years, levels/departments, classes, sections, streams, board templates, progression, authorized school selection | [SCHOOL-FOUNDATION.md](SCHOOL-FOUNDATION.md) |
| **Platform Administration** | PARTIALLY IMPLEMENTED (operators, roles, owner activation, organization lifecycle) | VERIFIED FOR TESTED SCOPE | Owner activation and operator gate **ACCEPTED** | Control Center, operator administration UI, expanded support workflows, catalogue/package/subscription/entitlement management; real owner not provisioned | [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md) |
| **Product identity (`BRAND-001`)** | IMPLEMENTED | VERIFIED (Vitest + browser) | **ACCEPTED** (Product Owner visual review) | Trademark, domain and tagline pending; minor visual limitations recorded | [BRAND-GUIDELINES.md](../BRAND-GUIDELINES.md) |
| **Admissions (MOD-01)** | NOT STARTED | NOT TESTED | — | Planned on `feature/admissions` after the foundation baseline | [IMPLEMENTATION-ROADMAP.md](../IMPLEMENTATION-ROADMAP.md) |
| **Student Management (MOD-02)** | NOT STARTED | NOT TESTED | — | Planned on `feature/students` | [IMPLEMENTATION-ROADMAP.md](../IMPLEMENTATION-ROADMAP.md) |
| **Student Fees (MOD-03)** | NOT STARTED | NOT TESTED | — | Planned on `feature/fees` | [IMPLEMENTATION-ROADMAP.md](../IMPLEMENTATION-ROADMAP.md) |
| **Shared Platform & Release** | PARTIALLY IMPLEMENTED | NOT ESTABLISHED (hosted CI) | — | Cloudflare PQC POC passed 4 gates separately; production hosting, storage, messaging, payments and DPDP qualification pending | [CLOUDFLARE-PQC-POC-REPORT.md](../CLOUDFLARE-PQC-POC-REPORT.md) |

## D. Completed and Accepted Milestones

- **Checkpoints 001–004:** local development and Git baseline, Fast/Full CI workflow definitions, 102 historical approved decisions (later approved records: see [ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md)).
- **Auth & Trust foundations (`AUTH-001`–`021`, `TRUST-001`–`014`):** identity, Argon2id, sessions, CSRF, rate limiting, Trust/School/Campus/Role/Support-grant/Approval foundations, Next.js design system and UI.
- **`FOUNDATION-RCA-002`:** fail-closed disposable database guards. **`DB-MIGRATION-001`:** verified backup and controlled `school_erp_dev` upgrade `0005` → `0020`.
- **`FOUNDATION-CLOSURE-002` — ACCEPTED (development scope, 10 December 2026):** `AUTH-CLOSURE-001` unified password sign-in; `AUTH-CLOSURE-002` capture-only dev/test delivery; `AUTH-CLOSURE-003` real-browser auth acceptance; `OWNER-ACTIVATION-001` CLI owner activation, verified-email gate and session revocation; `TRUST-ACCEPTANCE-001` full Trust journey in the browser.
- **`FOUNDATION-CLOSURE-002-ACCEPT` — ACCEPTED:** verified-email requirement for every platform operator regardless of authentication method; external identity-provider claims fail closed.
- **Master Product Module Catalogue — approved 10 December 2026** and aligned in the principal documents.
- **`DOC-KNOWLEDGE-001`:** permanent engineering knowledge base (`docs/completed-work/`).
- **`BRAND-001` — ACCEPTED (10 December 2026):** VEENAKSHARA identity across the web application, metadata and documentation.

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

## G. Deferred and Pending Items (not School Foundation blockers)

- **Production services:** email and SMS providers; payment provider selection and controlled activation; production storage and hosting; production qualification.
- **Hosted CI qualification** of the committed foundation.
- **Real Platform Owner provisioning** on the persistent environment (procedure: [PLATFORM-ADMINISTRATION.md](PLATFORM-ADMINISTRATION.md) §J; needs a real email provider there).
- **Legacy `school_erp_test` retirement** (separately controlled activity).
- **Broader Platform Administration:** Control Center, expanded support-access coverage and operator-side UI, subscription lifecycle and entitlement implementation.
- **Commercial:** packages and pricing; trademark registration; domain registration; tagline.
- **Native mobile applications** (APP-02, APP-03).
- **School selector** replacing manual School ID entry, and school-level context in the application bar for schools inside a Trust (School Foundation).

## H. Next Activity

**School Foundation** — academic years, academic levels and departments, classes, sections, streams, editable CBSE/CISCE/GSEB templates, progression rules, school-specific configuration and authorized school selection. Ready to begin when the Product Owner issues its task authorization; not started.

## I. Continuation Instructions for New Sessions

1. Read `AGENTS.md`, then this file, then **only** the module document(s) for the assigned task.
2. Do not repeat broad audits already recorded in `docs/completed-work/`; verify only where code changed or evidence conflicts.
3. Never run `pytest` against `school_erp_dev` or `school_erp_test`; use `infrastructure/verify-environment.ps1` (backend) and `infrastructure/e2e-environment.ps1` (browser).
4. Never stage, commit or push without explicit Product Owner authorization for that operation.
5. At milestone closure, update the module document, this file and `MILESTONE-REGISTER.md`.
