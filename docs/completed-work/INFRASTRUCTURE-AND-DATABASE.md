# Infrastructure and Database — Implementation Record

## A. Module Overview
- **Purpose:** Local Windows/Docker MariaDB infrastructure, three-identity least-privilege database separation, fail-closed migration/test guards, backup/restore drills, and CI/CD workflows.
- **Approved Scope & Decisions:** `ADR-009` (FastAPI + Next.js + Docker MariaDB + `uv`/`pnpm`), `ADR-010`, `ADR-011`, `004-A-01`, `004-E-03` ([ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md)).

## B. Current Implementation Summary
- **Implemented:** Docker `mariadb:11.8.10` (`school-erp-mariadb` on `127.0.0.1:3306`, external volume `school-erp-mariadb-data`), 3 least-privilege DB accounts (`school_erp_app`, `school_erp_authority`, `school_erp_migrator`), fail-closed `EnvironmentClass` & disposable target guards (`FOUNDATION-RCA-002`), `verify-environment.ps1` with `-RestoreCheck`, and `school_erp_dev` upgraded to Alembic `0021` (`DB-MIGRATION-002`, 11 December 2026).
- **Incomplete / Pending:** Retirement of legacy `school_erp_test` (`0019`, 38 tables); startup `alembic_version` compatibility check in FastAPI; file-backed `SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED` check; hosted CI execution of latest commits.

## C. Capability-Level Status Matrix

| Capability | Database | Backend | Frontend | Unit Tests | Integration Tests | Browser Acceptance | Runtime Readiness | Owner Acceptance | Overall Status |
|---|---|---|---|---|---|---|---|---|---|
| MariaDB Container & Persistent Volume | IMPLEMENTED | N/A | N/A | N/A | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | ACCEPTED FOR DEFINED MILESTONE | **IMPLEMENTED** |
| 3-Identity Least-Privilege Grants | IMPLEMENTED | IMPLEMENTED | N/A | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | PENDING REVIEW | **IMPLEMENTED** |
| Disposable Verification (`verify-environment.ps1`) | IMPLEMENTED | IMPLEMENTED | N/A | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | ACCEPTED FOR DEFINED MILESTONE | **IMPLEMENTED** |
| Full-Stack Browser Acceptance Harness (`e2e-environment.ps1`) | IMPLEMENTED (disposable DB) | IMPLEMENTED | IMPLEMENTED (Playwright specs) | N/A | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (latest `18/18`, run `b580895d`; earlier `15/15`, run `d3ae30e9`) | DEV/TEST ONLY | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| `school_erp_dev` (`0021`) Schema & Integrity | IMPLEMENTED | IMPLEMENTED | N/A | N/A | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | PENDING REVIEW | **IMPLEMENTED** |
| Startup Schema Compatibility Check | N/A | NOT STARTED | N/A | NOT TESTED | NOT TESTED | N/A | BLOCKED | PENDING REVIEW | **NOT STARTED** |
| Legacy `school_erp_test` Retirement | PARTIALLY IMPLEMENTED | N/A | N/A | N/A | N/A | N/A | PENDING | PENDING REVIEW | **DEFERRED** |

## D. Database Implementation
- **Persistent `school_erp_dev`:** `alembic_version = 0021` (`DB-MIGRATION-002`, 11 December 2026), `44` tables (`CHECK 160`, `FOREIGN KEY 94`, `PRIMARY KEY 44`, `UNIQUE 51`), `19` `permission` rows; `alembic check` clean. History: `0020` with 37 tables and 17 permissions after `DB-MIGRATION-001`.
- **Repository head `0021` (`PRIVACY-LEGAL-001-BE`, 11 December 2026):** adds `legal_document`, `legal_document_version`, `processing_purpose`, `policy_acceptance`, `consent_record`, `privacy_request`, `privacy_request_event` (44 tables at head), `legal_acceptance_json` on the two registration-intent tables, three platform roles and two permissions (`19` `permission` rows). Evidence tables are append-only for `school_erp_authority`; published legal text cannot be rewritten; `legal_document` and `processing_purpose` are migrator-written only. Downgrade refuses while legal evidence would be lost. Verified on disposable infrastructure only. **Persistent upgrade (separately authorized, after a verified backup):** `provision-database.ps1` → `alembic upgrade head` → `provision-database.ps1`.
- **Legacy `school_erp_test`:** Untouched at `0019`, `38` tables (includes `_t_scratch`, historical `INC-001` artifact). Retained read-only until separate retirement approval.
- **Database Identities & Grants:** Defined in `infrastructure/provision-database.ps1` (`$appWrites`, `$authorityWrites`, `school_erp_migrator`). `school_erp_app` and `school_erp_authority` have `SELECT` plus column-scoped `INSERT`/`UPDATE`, **zero `DELETE`**, zero DDL, and zero global admin privileges.
- **Data-Integrity Safeguards:** MariaDB `REPEATABLE READ` + `innodb_snapshot_isolation`; `service_transaction` retries `1020`/`1205`/`1213`; `hide_parameters=True` and `SET time_zone = '+00:00'` in `create_database_engine`.

## E. Backend Implementation
- `backend/app/db/config.py`: `EnvironmentClass` (`persistent_local_dev`, `persistent_local_test`, `disposable_verification`, `staging`, `production`), `app_settings()`, `authority_settings()`, `migrator_settings()`.
- `backend/app/db/engine.py`: `create_database_engine()`.
- `backend/app/db/session.py`: `get_session()` (`school_erp_app`) and `get_authority_session()` (`school_erp_authority`).
- `backend/app/db/safety.py`: `validate_disposable_target()`, `validate_migration_target()`, `load_disposable_identity()`, `validate_settings_consistency()` — blocks port `3306`, `school-erp-mariadb`, `school_erp_dev`, `school_erp_test` in tests.
- `backend/migrations/env.py`: `run_online()` calls `validate_migration_target()`.

## F. Frontend Implementation
- `web/next.config.ts`: `rewrites()` proxies `/api/v1/:path*` to `SCHOOL_ERP_API_ORIGIN` (`http://127.0.0.1:8000` in local dev) so session cookies stay first-party.
- `.claude/launch.json`: Defines `mock-api` (`8099`) and `web-dev-mock` (`3200`) only (not live FastAPI/Next.js on `8000`/`3000`).
- **Browser acceptance (`FOUNDATION-CLOSURE-002`):** `@playwright/test` `1.65.2` (exact devDependency, no browser download — uses the installed Microsoft Edge via `channel: "msedge"`). Specs in `web/e2e/` (`auth.spec.ts`, `trust.spec.ts`, `responsive.spec.ts`; config `web/e2e/playwright.config.ts`). Traces, videos and automatic screenshots are off; deliberate screenshots only on screens without secrets.

### Full-stack E2E harness — `infrastructure/e2e-environment.ps1` (new)
- **What it does:** creates its own MariaDB container/volume/network named `school-erp-verify-e2e-<run>` (accepted by the disposable-target guard), DB port `3323` by default (refuses `3306`/`8000`/`3000`), databases `school_erp_e2e_<run>_{dev,test}`, per-run random root/app/authority/migrator secrets in a temp work directory; migrates to head, provisions grants, runs `alembic check`; bootstraps a synthetic owner through the real CLI and runs negative CLI checks (second bootstrap, activation without a password source, weak password, repeat activation); activates the owner with a per-run random password on stdin and asserts `email_verified_at` is still `NULL`; starts FastAPI (`127.0.0.1:8011`, `SCHOOL_ERP_ENV=development`, file capture delivery) and a production Next.js build (`127.0.0.1:3011`) proxying to it; runs Playwright; then scans server logs **and the kept report** for any test password and fails if found; tears everything down (processes, container, volume, work directory including captured messages).
- **Kept evidence:** `%LOCALAPPDATA%\SchoolERP\reports\FOUNDATION-CLOSURE-002-<run>\` (`playwright-results.json`, `screenshots\`). Playwright per-test failure output goes to the work directory and is deleted (it can contain typed field values).
- **Options:** `-Hold` keeps the stack for iteration (writes `<work>\hold.env`; create `<work>\stop` to tear down), `-SkipBuild`, `-ReportDir`, `-PlaywrightArgs`, and `-Turnstile` (`SECURITY-FOUNDATION-001`). `-Turnstile` runs the API with `SCHOOL_ERP_TURNSTILE_MODE=enforce` and Cloudflare's **published always-pass test secret**, and builds the web app with Cloudflare's published test site key. The real widget and real Siteverify run, with no live credentials. It cannot be combined with `-SkipBuild`, and it sets `E2E_TURNSTILE=1` for `web/e2e/security.spec.ts`. The browser needs outbound access to `challenges.cloudflare.com`.
- **Security spec:** `web/e2e/security.spec.ts` (desktop project) checks page and API security headers, CSP enforcement without violations, framing denial and, with `-Turnstile`, the bot-check journey.
- `.claude/launch.json` also defines `web-prod-mock` (port `3210`, production `next start` against the mock API), used to inspect production headers locally.
- **Never touches** port `3306`, `school-erp-mariadb`, `school_erp_dev` or `school_erp_test`.

## G. Security and Authorization
- External secrets stored under `%LOCALAPPDATA%\SchoolERP\` (`app.env`, `authority.env`, `migrator.env`, `secrets/mariadb-root-password`). No network `root` user (`MARIADB_ROOT_HOST: localhost` in `infrastructure/compose.yaml`).
- **`SECURITY-FOUNDATION-001` (11 December 2026):** application account privileges re-verified unchanged (no grant broadened; app / authority / migrator separation intact); all SQL parameterized, no user-controlled sort columns; `pip-audit` and `pnpm audit` clean; secret scan of the working tree and Git history clean. See [APPLICATION-SECURITY.md](../APPLICATION-SECURITY.md) §6 and §8.
- Persistent migrations require `SCHOOL_ERP_ENV_CLASS`, `SCHOOL_ERP_PERSISTENT_MIGRATION_APPROVED=1`, `SCHOOL_ERP_PERSISTENT_MIGRATION_TARGET`, and `SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED=1`.

## H. Verification Evidence
- **Historical (`FOUNDATION-RCA-002`, 2026-12-10, Antigravity, reconciled by `GIT-RECON-001`):** `1,203` backend tests passed in disposable `school-erp-verify-7a1fdff0`, plus `alembic check`, 72 grants, backup/restore/restart/damaged-backup drills.
- **`DB-MIGRATION-001` (2026-12-10, Antigravity, `main` @ `1cb8fcc`):** All 8 gates **PASS**:
  - Verified `school_erp_dev` backup: `C:\Users\amitk\AppData\Local\SchoolERP\backups\DB-MIGRATION-001\school_erp_dev-0005-20261210-133551.sql` (`55,196` bytes, SHA-256 `F1473200EE70212EB2F95E7CB463633825827440608EF1D980C1670EBD90E6F4`, trailing `Dump completed`).
  - Disposable `-RestoreCheck` rehearsal (`school-erp-verify-c6a293c0-db`, port `3317`): **`1,204` passed, `0` failed, `0` skipped**, restored `0005` → `0020`, `alembic check` clean.
  - Persistent `school_erp_dev` upgraded `0005` → `0020` (15 revisions) in `2.922s`; table count `25` → `37`; `17` `permission` rows preserved; `CHECK TABLE` OK on all 37 tables; `36` scoped grants applied to `school_erp_dev` only; FastAPI (`8000`) `/api/v1/health` (`200`) & `/api/v1/auth/me` (`401`) and Next.js (`3000`) verified.
  - `school_erp_test` remained untouched (`0019`, 38 tables).
- **`FOUNDATION-CLOSURE-002` (2026-12-10, Claude, disposable only):**
  - Full backend suite via `verify-environment.ps1 -Port 3322` on the final source (`school-erp-verify-97ce3635`): **`1,238` passed, `0` failed, `0` skipped**; `0020 (head)`, `alembic check` clean, `72` table grants, backup/restore/compare, damaged-backup rejection and restart drills **VERIFIED**; no MariaDB error-123 lines in that run. An earlier run in the same assignment (`school-erp-verify-e2730480`) had `3` failures caused by this assignment's own changes (fixed) and logged error 123 four times (RISK-002-A pattern).
  - Browser acceptance via `e2e-environment.ps1` (run `d3ae30e9`): **`15/15` passed** (14 desktop, 1 mobile); secret scan clean; environment removed.
  - Persistent `school_erp_dev`, `school_erp_test` and `school-erp-mariadb` were not read or changed. No persistent migration was run.
- **`DB-MIGRATION-002` (2026-12-11, Claude, persistent `school_erp_dev`, authorized by the Product Owner):** all gates **PASS**:
  - **Gate A:** `school-erp-mariadb` healthy, MariaDB `11.8.10`; `school_erp_dev` at `0020` (37 tables, 17 `permission` rows; its only rows were `alembic_version` and the permission catalogue — no organizations, accounts or other application data); pending chain `0020` → `0021` only (single head, approved PRIVACY-LEGAL-001-BE scope, no destructive operations); no application connections and no backend/web listeners.
  - **Gate B:** consistent `mariadb-dump --single-transaction --routines --events` backup in `C:\Users\amitk\AppData\Local\SchoolERP\backups\DB-MIGRATION-002`: `school_erp_dev-0020-pre-20261211-055818.sql` (`88,417` bytes, SHA-256 `C80A4F0CC5EF2D27369BC355D4F3957D7551B39EA3E0E2169B76983DB3E08FC4`), ending `Dump completed`; restored into an isolated throwaway `mariadb:11.8.10` container (no network): revision `0020`, 37 tables, schema (columns, constraints, indexes, CHECK clauses: 1,112 lines) and permission data identical to the source. Throwaway container and volume removed.
  - **Gate C:** `alembic upgrade head` as `school_erp_migrator` through the persistent-migration guard (`SCHOOL_ERP_ENV_CLASS=persistent_local_dev`, approval, target `school_erp_dev`, backup-verified flags set for the command only): `0020` → `0021`, exit 0. Grants reconciled with `provision-database.ps1` (passwords reused, never printed): `77` table grants (`41` on `school_erp_dev`, `36` on `school_erp_test`).
  - **Gate D:** `alembic current` `0021 (head)`; `alembic check` clean; `44` tables (CHECK `160`, FOREIGN KEY `94`, PRIMARY KEY `44`, UNIQUE `51`); the 7 legal/privacy tables and 7 indexes exist; `legal_acceptance_json` (nullable) on both registration-intent tables; `19` `permission` rows (the 17 earlier rows unchanged); platform-role CHECK lists 6 roles; `11` legal documents (4 internal), `6` purposes all `REVIEW_REQUIRED`; `0` legal versions, acceptances, consents and requests (nothing published or invented); `0` role/audit rows created. Grants (normalized): nothing removed; exactly 5 added on `school_erp_dev` (authority: `legal_document_version`, `privacy_request` INSERT + listed UPDATE columns; `policy_acceptance`, `consent_record`, `privacy_request_event` INSERT on named columns). App and authority identities connected and read the new catalogues. Read-only application start: `/api/v1/health` `200`; legal catalogue `200`; state `FRONTEND_INTEGRATION_PENDING`, not enforced.
  - **Legacy `school_erp_test`:** revision `0019`, 38 tables, exact row counts and `CHECKSUM TABLE … EXTENDED` identical before and after. **Observation:** the provisioning script restored its documented `GRANT INSERT, UPDATE, DELETE ON school_erp_test._t_scratch TO school_erp_app` (absent before this run); this changes account privileges only, not the database's schema or data. **Corrected under GIT-CHECKPOINT-003 (11 December 2026, Product Owner authorized):** that grant was revoked (`REVOKE INSERT, UPDATE, DELETE ON school_erp_test._t_scratch FROM school_erp_app`); `school_erp_test` grants now match the recorded pre-migration baseline exactly (column order normalized); its schema and data were not touched. **Rule:** future dev-only grant reconciliation must not modify legacy `school_erp_test` privileges. `provision-database.ps1` still re-grants both databases and would re-add this grant if run unchanged; its redesign is a separate future task.
  - **Gate E:** post-migration backup `school_erp_dev-0021-post-20261211-060024.sql` (`108,181` bytes, SHA-256 `23303B22E3832984D128669DD5CE4D60BD706AE9AC43506BDAAD2594DDE71706`), revision `0021`, 44 tables, ending `Dump completed`; restored into a throwaway container and compared: schema and catalogue data identical (1,357 lines). (A first restore attempt was cut off by the image's temporary initialization server; repeated after the server was fully started.) Both backups retained.
  - No automated tests ran against the persistent database; migration evidence reused from PRIVACY-LEGAL-001-BE disposable runs.
- **`FOUNDATION-CLOSURE-002-ACCEPT` (2026-12-10, Claude, disposable only):** full backend suite on the final accepted source (`school-erp-verify-da71a059`): **`1,242` passed, `0` failed, `0` skipped**; `0020 (head)`, `alembic check` clean, `72` table grants, backup/restore/compare, damaged-backup rejection and restart drills **VERIFIED**; no error-123 lines. This is the latest backend evidence.
- **`BRAND-001` (2026-12-10, Claude, disposable only):** browser acceptance via `e2e-environment.ps1`: **`18/18`** (run `b580895d`; disposable environment removed). Three earlier runs in the activity failed only on new brand-spec assertions and were also removed. Backend not re-run (no backend change).
- **`SECURITY-FOUNDATION-001` (2026-12-11, Claude, disposable only):**
  - Full suite (`school-erp-verify-d34b3b00`, before the last Turnstile change): **`1,333` passed / 0 / 0**, all drills verified.
  - Focused set on the final source (`school-erp-verify-613654cb`): **`844` passed / 0 / 0**, drills verified.
  - Browser `-Turnstile` run (`school-erp-verify-e2e-81e2b023`): **`23/23`**.
  - Superseded runs: `1399474b`, `52f1dc7e`, and `f5f4ca17` (stopped; its leftover container, volume and network were removed manually). Error 123 appeared in two superseded runs without failures (RISK-002-A pattern).
  - Every disposable resource is removed; only `school-erp-mariadb` remains.
- **CI/CD Limitation:** Hosted GitHub Actions (`fast-ci.yml`, `full-ci.yml`) have not run the latest foundation commits.

## I. Outstanding Gaps and Limitations
- **Design Gap:** FastAPI does not check `alembic_version` against head at startup (`DB-ARCH-001`).
- **Design Gap:** `SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED=1` is a boolean env flag rather than a verified dump-file check.
- **Pending production infrastructure decisions:** production hosting and storage, production email/SMS providers, payment provider, and production qualification (none selected or approved).
- **DEFERRED (Product Owner, 10 December 2026):** legacy `school_erp_test` database retirement (separate authorization and backup); hosted CI qualification (GitHub Actions `fast-ci.yml` / `full-ci.yml` have not run the foundation) and production qualification.
- **Deferred / Pending:**  leftover Docker volume `school-erp-verify-0c8e1fe5-data` disposition (observation 2026-12-10, `FOUNDATION-CLOSURE-002`: `docker volume ls` lists only `school-erp-mariadb-data`; this assignment did not delete it and cannot say when it was removed); `INC-001` historical record preserved in [FOUNDATION-RISKS-AND-INCIDENTS.md](../FOUNDATION-RISKS-AND-INCIDENTS.md).

## J. Dependencies and Next Work
- Before running `provision-database.ps1` against the persistent environment again, prevent it from changing legacy `school_erp_test` privileges (separate task; see the `DB-MIGRATION-002` correction).
- Add startup schema compatibility check (optional/separate task) and retire `school_erp_test` when authorized by Product Owner.

## K. Relevant Milestone History
See [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) (`Checkpoint 001`, `Checkpoint 002`, `INC-001`, `FOUNDATION-RCA-002`, `DB-ARCH-001`, `DB-MIGRATION-001`, `FOUNDATION-CLOSURE-002`, `DB-MIGRATION-002`).

## L. Maintenance Metadata
- **Last Updated:** 2026-12-11 | **Last Activity:** `SECURITY-FOUNDATION-001` (evidence `d34b3b00`, `613654cb`, `e2e-81e2b023`; acceptance pending); before that `GIT-CHECKPOINT-002` reconciliation (evidence `da71a059`, `b580895d`) | **Baseline:** `GIT-CHECKPOINT-002` commit on `main` (parent `1cb8fcc`) | **Workstream:** Infrastructure & Database
