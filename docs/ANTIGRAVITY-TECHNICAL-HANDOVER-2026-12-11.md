# VEENAKSHARA — Technical Handover to Antigravity (11 December 2026)

> **Purpose:** this is the permanent technical baseline for Antigravity, which becomes the sole implementation agent (frontend and backend) under GOV-002 ([`AGENTS.md`](../AGENTS.md)). It is written so that work can resume without any earlier conversation history.
> **Baseline:** branch `main`. The `EOD-CHECKPOINT-004` commit contains this document; the commit SHA is recorded in [`completed-work/MILESTONE-REGISTER.md`](completed-work/MILESTONE-REGISTER.md) and `git log`.
> **Authority:**
> - this document records facts;
> - [`AGENTS.md`](../AGENTS.md) governs process;
> - [`ENGINEERING-STANDARDS.md`](ENGINEERING-STANDARDS.md) governs code;
> - [`completed-work/PROJECT-STATUS.md`](completed-work/PROJECT-STATUS.md) is the living status.
> Where they differ, the governance documents win. Report the discrepancy rather than resolving it silently.

---

## A. Product identity

- **Product:** **VEENAKSHARA** (वीणाक्षर), a multi-tenant School Management ERP by **AMANEX Tech Services LLP**.
- **Who it serves:** educational Trusts (organizations) and their schools, plus standalone schools. One user may hold access to several schools.
- **Customer autonomy:** authorized administrators manage hierarchy, roles and policies through the UI.
- **Release 1 scope** ([`PRODUCT-SCOPE.md`](PRODUCT-SCOPE.md)):
  - Admissions, Student Management and Student Fee Management;
  - the shared Authentication, Trust/Organization, School and Platform Administration foundations.
  - None of the three business modules is started.
- **Pilot data:** synthetic only. Three differently structured schools and about 3,000 synthetic students are planned; no real customer data.
- **Branding:** [`BRAND-GUIDELINES.md`](BRAND-GUIDELINES.md).
  - Logo assets live in `web/public/brand/`.
  - Logo components: `BrandLogo`, `BrandEmblem` and `BrandIdentity` (`web/src/design-system/brand.tsx`).
  - Never redesign the logo.
  - Never rename technical identifiers (repository `school-erp`, packages, API paths, database objects, permission codes) because of the brand.

## B. Technology stack (verified 11 December 2026 from the repository and installed tools)

| Component | Version | Source / location |
|---|---|---|
| Python | 3.13.18 (`requires-python >= 3.13`) | `backend/.venv`, `backend/pyproject.toml` |
| uv | 0.13.12 | `backend/uv.lock` |
| FastAPI | 0.165.2 (`fastapi[standard]`, includes uvicorn) | `backend/pyproject.toml` |
| Pydantic | 2.14.4 | installed |
| SQLAlchemy | 2.1.10 | installed |
| Alembic | 1.20.1 | `backend/migrations/` |
| PyMySQL | 2.2.8 | installed |
| argon2-cffi, phonenumbers, tzdata | see `pyproject.toml` | password hashing, phone validation, time zones |
| pytest | ≥ 8 (dev group) | `backend/tests/` |
| MariaDB | 11.8.10 (image `mariadb:11.8.10`) | `infrastructure/compose.yaml`, container `school-erp-mariadb`, volume `school-erp-mariadb-data` |
| Docker | 29.10.1 | Docker Desktop |
| Node.js | 26.14.0 | installed |
| pnpm | 12.8.1 (`packageManager`) | `web/pnpm-lock.yaml` |
| Next.js | 16.5.0 (`cacheComponents: true`) | `web/package.json`, `web/next.config.ts` |
| React / React DOM | 19.3.1 | `web/package.json` |
| TypeScript | 5.9.3 | installed |
| Tailwind CSS | 4.3.3 | `web/src/design-system/themes.css` |
| ESLint | 9.39.5 | `web/eslint.config.*` |
| Vitest | 5.1.2 | `web/tests/` |
| Playwright | 1.65.2 | `web/e2e/` |

**Migration head:** `0021_legal_and_privacy_foundation`. Persistent `school_erp_dev` was upgraded to `0021` in `DB-MIGRATION-002`. The live database version was not re-queried for this handover.

**Next.js 16.5 caution:** read `web/AGENTS.md` and the guides in `web/node_modules/next/dist/docs/` before using framework APIs.

## C. Repository structure

```
D:\School-ERP
├── AGENTS.md                  root governance (mandatory, read first)
├── School_ERP_MVP_Activity_Tracker.xlsx   approved tracked workbook (do not move or exclude)
├── backend/                   FastAPI application (uv project)
│   ├── app/
│   │   ├── main.py            app factory, routers, error handlers (correlation id)
│   │   ├── errors.py          domain errors → HTTP mapping
│   │   ├── validation.py      shared validators
│   │   ├── api/               thin routers: auth, organizations, legal, platform, schemas …
│   │   ├── authn/             identity, sessions, OTP, recovery, profile, policy, delivery adapters
│   │   ├── authz/             roles, permissions, access resolution (`resolve`)
│   │   ├── audit/             audit/security events, denials (`guarded`), read repository
│   │   ├── organizations/     Trusts, schools, campuses, memberships
│   │   ├── platform/          operators, roles, support grants, suspension, registry, admin CLI
│   │   ├── legal/             legal documents, consents, privacy requests
│   │   └── db/                engines/sessions, transaction.py, safety.py, patterns.py, columns.py
│   ├── migrations/versions/   Alembic 0001 … 0021
│   ├── tests/                 pytest (unit + integration via disposable DB)
│   ├── .env.*.example         variable names only (no secrets)
│   └── README.md              setup, migrate, database accounts, CLI
├── web/                       Next.js application (pnpm)
│   ├── AGENTS.md              frontend rules
│   ├── src/app/               routes (see §F and §E)
│   ├── src/design-system/     institutional/public design system
│   ├── src/components/        platform/, legal/, auth/, trusts/, account/, dashboard/, …
│   ├── src/lib/               api/ clients, session.tsx, use-resource.ts, format.ts, entry.ts …
│   ├── security-headers.mjs   CSP and headers
│   ├── tests/                 Vitest (components/, contract/openapi.json, support/mock-api.mjs)
│   └── e2e/                   Playwright specs + playwright.config.ts
├── infrastructure/            compose.yaml, provision-database.ps1, verify-environment.ps1, e2e-environment.ps1
└── docs/                      governance, architecture, API reference, risks, legal drafts,
    └── completed-work/        permanent engineering knowledge base (status, module records, milestones)
```

**Testing infrastructure:**
- **Backend:**
  - Unit tests: `uv run --frozen pytest`, no database.
  - Integration tests: only through `infrastructure/verify-environment.ps1`, which builds a disposable MariaDB, migrates it, runs the selected tests, runs the backup and restore drills, and removes it. Example: `.\infrastructure\verify-environment.ps1 -PytestArgs @('-q','-p','no:cacheprovider','tests/test_x.py')`.
- **Frontend:**
  - Vitest with a synthetic mock API (`web/tests/support/mock-api.mjs`).
  - Browser runs: `infrastructure/e2e-environment.ps1`, a disposable full stack. Add `-Turnstile` for bot-check work.
  - `.claude/launch.json` defines mock-API preview servers.

## D. Local environment

- **Database:** a single MariaDB container, `school-erp-mariadb`.
  - Databases: persistent `school_erp_dev` (synthetic QA data), legacy `school_erp_test`, and disposable verification databases.
  - **Protect `school_erp_dev`:**
    - never run tests against it;
    - never run `docker compose down -v` and never delete the volume;
    - change its data only through supported CLI/API paths, after a verified backup and with Product Owner authorization.
  - Migrations to it need explicit authorization. Backups are kept under `%LOCALAPPDATA%\SchoolERP\backups\`.
- **Configuration and secrets (contents never copied into the repository or reports):**
  - `%LOCALAPPDATA%\SchoolERP\` holds `app.env`, `authority.env` and `migrator.env`. These are the three database identities, created by `provision-database.ps1`.
  - `%LOCALAPPDATA%\SchoolERP\secrets\` holds the MariaDB root password and the DPAPI-protected development account credentials (`dev-accounts\`).
  - `web/.env.local` (git-ignored) holds local frontend settings, for example the Turnstile test site key.
  - `backend/.env.*.example` list the variable names.
  - Key variables:
    - `SCHOOL_ERP_ENV` (runtime: development/test/staging/production);
    - `SCHOOL_ERP_ENV_CLASS` (database target guard);
    - `SCHOOL_ERP_API_ORIGIN` (frontend → backend).
  - Production startup rejects development test credentials and weak secrets. **Keep that validation.**
- **Startup (development):**
  - Backend: from `backend/`, `uv run --no-sync --env-file <app.env> --env-file <authority.env> uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload`.
  - Frontend: from `web/`, with `SCHOOL_ERP_API_ORIGIN=http://127.0.0.1:8000`, `pnpm dev --hostname 127.0.0.1 --port 3000`.
  - The Product Owner's desktop launcher `Start-School-ERP.ps1` (outside the repository) does both and opens `http://127.0.0.1:3000/`.
  - Health check: `GET /api/v1/health`.
  - Do not kill the Product Owner's running `:8000` / `:3000` services.
- **Development identities** (synthetic, in `school_erp_dev`; credentials DPAPI-protected, never printed):
  - `dev.platform.owner` (Platform Owner, display name Amit Kadia);
  - `dev.legal.editor` and `dev.legal.publisher`;
  - the QA Trust's Trustee (`TENANT_SUPER_ADMIN`) and Principal (Trust-defined `SCHOOL_ADMINISTRATOR` at school scope).
  - Procedure: [`PLATFORM-ADMINISTRATION.md`](completed-work/PLATFORM-ADMINISTRATION.md) §J.

## E. Authentication and authorization

- **Two sign-in entry points only:**
  - `/platform` for Platform Administration (`PlatformEntry`, `web/src/components/auth/entry.tsx`);
  - `/` for institutional users.
  - `/login` redirects (307) to `/`, keeping the query.
  - A sign-in at the wrong entry is signed out again and refused. Sign-out returns to the account's own entry.
- **One shared engine** (`backend/app/authn/`):
  - Password sign-in by username, verified email or verified mobile (`POST /auth/login/password`, Argon2id).
  - Email and mobile OTP alternatives and recovery. Delivery is capture-only in development; real email and SMS providers are not yet approved.
  - Registration: username; legal notices are optional outside production.
  - External identity provider endpoints exist but return `503 IDP_NOT_CONFIGURED` (no approved provider contract).
  - **Not approved:** authenticator-app TOTP/MFA (superseded, `AUTH-SEC-004`). Do not add it.
- **Sessions:**
  - Server-side `AuthSession` with an 8 h absolute timeout, a 30 min idle timeout and an activity update at most once per minute.
  - HttpOnly cookie and HMAC CSRF (pre-auth and session-bound).
  - Rate limiting per identifier and per account.
  - Validation is read-only; the activity update is a separate skippable transaction (REL-001).
- **Turnstile:** Cloudflare Turnstile on public auth forms (`components/auth/bot-check.tsx`, `lib/turnstile.ts`, backend verification). Development may use only Cloudflare's published test keys. Never disable it.
- **Platform roles** (`backend/app/platform/models.py`):
  - `PLATFORM_OWNER`;
  - `PLATFORM_SUPPORT`;
  - `PLATFORM_SECURITY`;
  - `PLATFORM_LEGAL_EDITOR`;
  - `PLATFORM_LEGAL_PUBLISHER`;
  - `PLATFORM_PRIVACY`.
- **Platform operator rules:**
  - Operators are administered only through the migrator-held CLI (`python -m app.platform.cli`: `bootstrap`, `add-operator`, `grant-operator-role`, `activate-owner`, `activate-operator`, `set-operator-name`, …).
  - An operator needs a verified email before holding any authority (`PLATFORM_ACTIVATION_PENDING` until then).
  - Operators never hold tenant memberships.
  - Deactivation or role revocation revokes their sessions.
  - At least one active owner is always kept.
  - The Platform Owner also holds the legal-draft and publish authority (Group B decision).
- **Tenant authorization:**
  - Organization memberships plus role grants at organization or school scope (Release 1 has no class- or department-level grants).
  - Built-in `TENANT_SUPER_ADMIN` (the Trustee or first Super Administrator); other roles, such as `SCHOOL_ADMINISTRATOR`, are Trust-defined from templates.
  - Permissions are resolved by `app/authz/access.py::resolve` and checked in services.
  - Authority is never inferred from a username, email or route.
- **Isolation:**
  - Every tenant read and write is scoped to the actor's memberships and school grants.
  - Platform reads expose registry metadata only, never student, guardian or fee data.
- **Support access:**
  - Institution-authorized, scoped, expiring (maximum 7 days), revocable and audited grants; customer-visible.
  - Today only `GET /organizations/{id}` honours `X-Support-Grant-Id`.
  - There is no operator-side support screen.

## F. Platform Administration (13 pages, `/platform/*`)

Shell: `components/platform/shell.tsx`. Gate: `gate.tsx`. Pages: `components/platform/pages/*`. API clients: `lib/api/platform.ts` and `platform-legal.ts`. Backend: `app/api/platform.py` and `app/platform/registry.py`.

| # | Page | Route | Status |
|---|---|---|---|
| 1 | Overview | `/platform` | **Functional.** Real metrics (Trusts, Schools, Active Operators, Pending Actions), quick actions and recent activity. The Pending Actions definition is proposed and awaits Product Owner confirmation. |
| 2 | Organizations directory | `/platform/organizations` | **Functional, read.** Search, status filter, pagination. |
| 3 | Organization detail | `/platform/organizations/[organizationId]` | **Functional.** Tabs, schools, administrator status; lifecycle activate/deactivate with reason and `row_version`. |
| 4 | Register Trust | `/platform/organizations/new` | **Functional.** Wizard: `POST /organizations` (idempotent), then the first Super Administrator invitation. |
| 5 | Schools directory | `/platform/schools` | **Functional, read.** |
| 6 | School detail | `/platform/schools/[schoolId]` | **Read-only.** School lifecycle is not available (needs a product decision). |
| 7 | Onboard School | `/platform/schools/new` | **Functional.** Standalone school plus first administrator. |
| 8 | Operators | `/platform/operators` | **Read-only directory.** No emails are shown. Invitation and role management are **planned** and need a security design and approval. |
| 9 | Legal Documents | `/platform/legal` | **Functional.** Draft, review, publish and discard by the Owner, Editor or Publisher per role; version history is preserved. |
| 10 | Support Access | `/platform/support` | **Read-only.** Grants list. A request workflow is **planned**. |
| 11 | Audit Logs | `/platform/audit` | **Functional, read.** Filters, pagination, event detail with redaction. |
| 12 | Configuration | `/platform/settings` | **Read-only and informational.** Settings management is **planned**. |
| 13 | My Account | `/platform/account` | **Functional.** Profile name edit (`PATCH /auth/me/profile`), password security, sessions. |

**Shared primitives:** `DataTable`, `Pager` and `notPermitted` are shared in `ui.tsx` (`PRE-COMMIT-HEALTH-001`).

**Needs approval before building:**
- school lifecycle;
- operator invitation and role management in the UI;
- the support request workflow;
- registration number, state and city fields (C9 migration proposal, not applied);
- the broader Control Center, packages, subscriptions and entitlements.

**Legacy routes:** `/trusts/platform`, `/trusts/new` and `/trusts/onboard-school` still exist (see §J, H-01).

## G. Legal and privacy

- **Seven demonstration legal documents** are published (`1.0-demo`, `LEGAL-DEMO-001`) in `school_erp_dev`:
  - Privacy Policy;
  - Terms of Service;
  - Cookie Policy;
  - Data Collection Notice;
  - Data Rights & Grievance Policy;
  - Acceptable Use Policy;
  - Security & Privacy Statement.
  - Drafts are in `docs/legal-drafts/`.
  - **This is demonstration content, not legally approved.**
- **Frontend:**
  - Public pages at `/legal/[slug]`.
  - The footer links come from `legal-catalog.ts`.
  - Safe return to Platform with `?from=platform`.
- **APIs** (`backend/app/api/legal.py`; reference in [`FOUNDATION-API-REFERENCE.md`](FOUNDATION-API-REFERENCE.md)):
  - Public: documents, current version, version history, version by id, registration requirements, processing purposes.
  - Account: legal status, acceptance, consents and history, consent withdrawal, privacy requests (create, list, detail, withdraw, reply).
  - Tenant: privacy requests for the organization.
  - Platform: legal document administration (list, version detail, draft, discard, publish) and the privacy-request console.
- **Authority:**
  - Drafting: `PLATFORM_LEGAL_EDITOR` and `PLATFORM_OWNER`.
  - Publishing: `PLATFORM_LEGAL_PUBLISHER` and `PLATFORM_OWNER`.
  - Published versions are immutable. Superseded versions stay readable with the same SHA-256, and history is never deleted.
  - There is no in-place draft edit; use "Revise as new draft".
- **Outstanding:**
  - qualified legal review and Product Owner approval of the texts;
  - legal-basis classification;
  - retention periods;
  - grievance officer / DPO contact;
  - an identity-verified alternative request channel;
  - production enforcement (`SCHOOL_ERP_LEGAL_ACCEPTANCE=enforce`);
  - **institutional frontend integration** of legal acceptance at registration, consents and privacy requests (FE-03 / FE-04 pending: confirm against [`PROJECT-STATUS.md`](completed-work/PROJECT-STATUS.md) §G before starting).

## H. Design system

Authoritative rules: [`ENGINEERING-STANDARDS.md`](ENGINEERING-STANDARDS.md) §1–2.

- **Institutional and public:** `web/src/design-system/` (Tailwind 4, `themes.css`, brand tokens).
- **Platform Administration:** `components/platform/ui.tsx` plus `platform.css` (`pa-` prefix).
  - Approved design: navy `#102C59`, saffron-orange `#E87924`, colourful outline icons, white cards, VEENAKSHARA / वीणाक्षर, an enlarged square logo, a single-row desktop header, a collapsible sidebar and a compact navy footer with all seven legal links.
- **Navy:** Platform navy and the brand navy `#082A59` differ **intentionally**.
- **Policy:** reuse existing components and tokens, keep the two shells separate, and create no new per-module design system.

## I. Completed milestones (11 December 2026)

Evidence lives in [`MILESTONE-REGISTER.md`](completed-work/MILESTONE-REGISTER.md) and the module records. All verification is **focused**; no full regression was run for these milestones (GOV-001).

- **Platform foundations:** operators, roles, CLI, owner activation, legal administration authority. The last full disposable backend suite was `1,242/1,242` (`FOUNDATION-CLOSURE-002-ACCEPT`, 10 December), before the later changes.
- **`PLATFORM-ADMIN-UI-013`:** the 13 Platform pages with the approved shell.
- **`GROUP-A-UI-FIX-001`:** back navigation, wizard cancel/previous and leave guard, typography tokens.
- **`GROUP-B-LEGAL-AND-UX-001`:**
  - Platform Owner legal authority;
  - the `/platform/legal` workflow;
  - public legal pages in the shared navy frame.
  - Backend `57/57` and Vitest `119/119`; the Playwright `group-b` run was **blocked** (unresolved harness sign-in).
- **`GROUP-C-PLATFORM-OPERATIONS-001`:**
  - Registry, metrics, operators, audit and support-grant read APIs.
  - Own-profile name API.
  - `set-operator-name` CLI; **owner display name corrected** to Amit Kadia (persistent dev, after a backup).
  - Every Platform page connected to real data.
  - Backend `19/19`; Vitest `28/28`; browser walkthrough on the dev backend.
- **`PRE-COMMIT-HEALTH-001`:**
  - **REL-001** session concurrency correction (72/72 concurrent validations and requests succeed, versus 28/72 and 30/72 before).
  - **Request de-duplication** in `useResource` (requests per Platform load halved).
  - **Shared Platform `DataTable` / `Pager` / `notPermitted`**.
  - Shared `app/db/patterns.py`.
  - SQL statement budgets: 6–10 per request, constant in row count.
  - Backend `36` + `9` passed; Vitest `86/86`; browser at desktop and 375 px.
- **`EOD-CHECKPOINT-004`:** engineering standards adopted, GOV-002 ownership, this handover, Git checkpoint.

## J. Open risks and deferred decisions

The full register is [`FOUNDATION-RISKS-AND-INCIDENTS.md`](FOUNDATION-RISKS-AND-INCIDENTS.md); it is preserved, not replaced.

| Item | Status | Notes |
|---|---|---|
| **RISK-002 — intermittent `/auth/me` `500`** | **OPEN — MONITORING** | Seen once during Group C. Not reproduced in 72 concurrent attempts, and the traceback was not captured. The `409` part is fixed (REL-001), but **the 500 is not**. If it recurs, capture the backend console traceback with its correlation id. |
| RISK-002-B | OPEN — MONITORING | Intermittent authorization fixture failures (`campus.manage`, `support_grant.view`). No bypass demonstrated. |
| RISK-001 | OPEN — MONITORING | Intermittent conflict in the sole-admin recovery test. |
| H-01 legacy Platform routes | Deferred, accepted direction | Redirect `/trusts/platform` → `/platform`, `/trusts/new` → `/platform/organizations/new`, `/trusts/onboard-school` → `/platform/schools/new`, and remove the three owner links in `web/src/components/app-shell.tsx` (lines ~97–99). Keep `/trusts` and `/trusts/[trustId]` (institutional). Affected: `web/src/app/trusts/{platform,new,onboard-school}/page.tsx`, `components/trusts/platform.tsx` / `register.tsx` and the onboarding component (retire after redirect), `components/dashboard/platform-workspace.tsx` links, tests that reference these routes (as of this checkpoint): `web/e2e/auth.spec.ts`, `trust.spec.ts`, `veenakshara.spec.ts`, `dashboard-workspaces.spec.ts`; `web/tests/components/brand.test.tsx`, `dashboard-workspaces.test.tsx`, `registration-lifecycle.test.tsx`, `trust-foundation.test.tsx`. |
| H-02 `platform-workspace.tsx` | Deferred | Not used by any route; imported only by `tests/components/dashboard-workspaces.test.tsx`. Retire it with its test after confirming no supported flow uses it. |
| School lifecycle design | Needs a product decision | Effects on sign-in, records and billing. |
| Operator invitation and role management UI | Needs a security design and approval | Operators are CLI-only today. |
| Support request workflow | Planned | Only grants exist today. |
| Registration number / state / city | Proposal C9, not applied | Needs a migration authorization. |
| Audit filter indexes (H-07) | Only if volume warrants | Additive migration; needs approval. |
| Platform CSS token cleanup (H-04, H-05, H-08) | P3 | Gradual, with visual comparison. |
| Legal/privacy institutional frontend and legal approval | Pending | See §G. |
| Playwright `group-b` harness sign-in | Blocked | See [`PLATFORM-ADMINISTRATION.md`](completed-work/PLATFORM-ADMINISTRATION.md) §I. |
| Production | **Not approved** | Hosting, storage, email/SMS and payment providers, production Turnstile widget and Cloudflare edge controls, hosted CI qualification, real Platform Owner provisioning, production qualification. Nothing here is production-ready or production-qualified. |

## K. Recommended next direction (not started)

Follow the Product Owner priority sequence in [`PROJECT-STATUS.md`](completed-work/PROJECT-STATUS.md) §H and [`IMPLEMENTATION-ROADMAP.md`](IMPLEMENTATION-ROADMAP.md). Each item needs its own assignment. The practical order:

1. **Product Owner checkpoint review** of the Platform Administration pages on the development backend, and the decisions listed in §J.
2. **Legal/privacy institutional frontend** (registration acceptance, consents, privacy requests: FE-03 / FE-04), which is already backed by accepted backend APIs.
3. **Small focused cleanup:** H-01 redirects and H-02 retirement, with their tests.
4. **Foundation acceptance** (`FOUNDATION-ACCEPTANCE`), including an authorized full regression, then **School Foundation** (academic years, levels, classes, sections, streams).
5. Only after that: Release 1 business modules on `feature/admissions`, `feature/students` and `feature/fees`.

## L. Operational rules for Antigravity

This summarizes the mandatory workflow in [`AGENTS.md`](../AGENTS.md). Read the full text there.

1. **Read before coding:** the root and subdirectory `AGENTS.md`, `PROJECT-STATUS.md` and the module record, `ENGINEERING-STANDARDS.md`, the architecture, the API contracts, the related code and the open risks.
2. **Reuse before creating:** search for components, tokens, APIs, services, repositories, validators, auth helpers, formatters and test helpers.
3. **Work within the approved scope.** No unrequested features. For a consequential decision, document the options and stop.
4. **Verify proportionately:**
   - UI: TypeScript, affected-file ESLint, focused Vitest and a browser check.
   - Backend: focused tests in the disposable database.
   - Shared code: also test the affected consumers.
   - No full regression without authorization. After two failed corrective attempts on the same issue, stop and report.
5. **Pre-commit health review** before each major checkpoint, proportional to the change.
6. **Stop at the Git boundary.** No stage, commit, push, rebase, reset, clean or force-push without explicit Product Owner authorization.
7. **Never:**
   - test against `school_erp_dev` / `school_erp_test`;
   - apply migrations to persistent databases without approval;
   - log or report secrets;
   - disable Turnstile;
   - weaken production startup validation;
   - infer authority from names or emails.
8. **At milestone closure,** update `docs/completed-work/` (module record, `PROJECT-STATUS.md`, `MILESTONE-REGISTER.md`), the API reference and the risk register as applicable.
