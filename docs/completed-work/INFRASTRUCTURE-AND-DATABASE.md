# Infrastructure and Database — Implementation Record

## A. Module Overview
- **Purpose:** Local Windows/Docker MariaDB infrastructure, three-identity least-privilege database separation, fail-closed migration/test guards, backup/restore drills, and CI/CD workflows.
- **Approved Scope & Decisions:** `ADR-009` (FastAPI + Next.js + Docker MariaDB + `uv`/`pnpm`), `ADR-010`, `ADR-011`, `004-A-01`, `004-E-03` ([ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md)).

## B. Current Implementation Summary
- **Implemented:** Docker `mariadb:11.8.10` (`school-erp-mariadb` on `127.0.0.1:3306`, external volume `school-erp-mariadb-data`), 3 least-privilege DB accounts (`school_erp_app`, `school_erp_authority`, `school_erp_migrator`), fail-closed `EnvironmentClass` & disposable target guards (`FOUNDATION-RCA-002`), `verify-environment.ps1` with `-RestoreCheck`, and `school_erp_dev` upgraded to Alembic `0020`.
- **Incomplete / Pending:** Retirement of legacy `school_erp_test` (`0019`, 38 tables); startup `alembic_version` compatibility check in FastAPI; file-backed `SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED` check; hosted CI execution of latest commits.

## C. Capability-Level Status Matrix

| Capability | Database | Backend | Frontend | Unit Tests | Integration Tests | Browser Acceptance | Runtime Readiness | Owner Acceptance | Overall Status |
|---|---|---|---|---|---|---|---|---|---|
| MariaDB Container & Persistent Volume | IMPLEMENTED | N/A | N/A | N/A | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | ACCEPTED FOR DEFINED MILESTONE | **IMPLEMENTED** |
| 3-Identity Least-Privilege Grants | IMPLEMENTED | IMPLEMENTED | N/A | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | PENDING REVIEW | **IMPLEMENTED** |
| Disposable Verification (`verify-environment.ps1`) | IMPLEMENTED | IMPLEMENTED | N/A | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | ACCEPTED FOR DEFINED MILESTONE | **IMPLEMENTED** |
| Full-Stack Browser Acceptance Harness (`e2e-environment.ps1`) | IMPLEMENTED (disposable DB) | IMPLEMENTED | IMPLEMENTED (Playwright specs) | N/A | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (latest `18/18`, run `b580895d`; earlier `15/15`, run `d3ae30e9`) | DEV/TEST ONLY | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| `school_erp_dev` (`0020`) Schema & Integrity | IMPLEMENTED | IMPLEMENTED | N/A | N/A | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | PENDING REVIEW | **IMPLEMENTED** |
| Startup Schema Compatibility Check | N/A | NOT STARTED | N/A | NOT TESTED | NOT TESTED | N/A | BLOCKED | PENDING REVIEW | **NOT STARTED** |
| Legacy `school_erp_test` Retirement | PARTIALLY IMPLEMENTED | N/A | N/A | N/A | N/A | N/A | PENDING | PENDING REVIEW | **DEFERRED** |

## D. Database Implementation
- **Persistent `school_erp_dev`:** `alembic_version = 0020`, `37` tables (`CHECK 129`, `FOREIGN KEY 80`, `PRIMARY KEY 37`, `UNIQUE 45`), `17` `permission` rows (`CHECK TABLE` OK across all 37 tables).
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
- **Options:** `-Hold` keeps the stack for iteration (writes `<work>\hold.env`; create `<work>\stop` to tear down), `-SkipBuild`, `-ReportDir`, `-PlaywrightArgs`.
- **Never touches** port `3306`, `school-erp-mariadb`, `school_erp_dev` or `school_erp_test`.

## G. Security and Authorization
- External secrets stored under `%LOCALAPPDATA%\SchoolERP\` (`app.env`, `authority.env`, `migrator.env`, `secrets/mariadb-root-password`). No network `root` user (`MARIADB_ROOT_HOST: localhost` in `infrastructure/compose.yaml`).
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
- **`FOUNDATION-CLOSURE-002-ACCEPT` (2026-12-10, Claude, disposable only):** full backend suite on the final accepted source (`school-erp-verify-da71a059`): **`1,242` passed, `0` failed, `0` skipped**; `0020 (head)`, `alembic check` clean, `72` table grants, backup/restore/compare, damaged-backup rejection and restart drills **VERIFIED**; no error-123 lines. This is the latest backend evidence.
- **`BRAND-001` (2026-12-10, Claude, disposable only):** browser acceptance via `e2e-environment.ps1`: **`18/18`** (run `b580895d`; disposable environment removed). Three earlier runs in the activity failed only on new brand-spec assertions and were also removed. Backend not re-run (no backend change).
- **CI/CD Limitation:** Hosted GitHub Actions (`fast-ci.yml`, `full-ci.yml`) have not run the latest foundation commits.

## I. Outstanding Gaps and Limitations
- **Design Gap:** FastAPI does not check `alembic_version` against head at startup (`DB-ARCH-001`).
- **Design Gap:** `SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED=1` is a boolean env flag rather than a verified dump-file check.
- **Pending production infrastructure decisions:** production hosting and storage, production email/SMS providers, payment provider, and production qualification (none selected or approved).
- **DEFERRED (Product Owner, 10 December 2026):** legacy `school_erp_test` database retirement (separate authorization and backup); hosted CI qualification (GitHub Actions `fast-ci.yml` / `full-ci.yml` have not run the foundation) and production qualification.
- **Deferred / Pending:**  leftover Docker volume `school-erp-verify-0c8e1fe5-data` disposition (observation 2026-12-10, `FOUNDATION-CLOSURE-002`: `docker volume ls` lists only `school-erp-mariadb-data`; this assignment did not delete it and cannot say when it was removed); `INC-001` historical record preserved in [FOUNDATION-RISKS-AND-INCIDENTS.md](../FOUNDATION-RISKS-AND-INCIDENTS.md).

## J. Dependencies and Next Work
- Add startup schema compatibility check (optional/separate task) and retire `school_erp_test` when authorized by Product Owner.

## K. Relevant Milestone History
See [MILESTONE-REGISTER.md](MILESTONE-REGISTER.md) (`Checkpoint 001`, `Checkpoint 002`, `INC-001`, `FOUNDATION-RCA-002`, `DB-ARCH-001`, `DB-MIGRATION-001`, `FOUNDATION-CLOSURE-002`).

## L. Maintenance Metadata
- **Last Updated:** 2026-12-10 | **Last Activity:** `GIT-CHECKPOINT-002` reconciliation (latest evidence `da71a059`, `b580895d`) | **Baseline:** `GIT-CHECKPOINT-002` commit on `main` (parent `1cb8fcc`) | **Workstream:** Infrastructure & Database
