# Infrastructure and Database — Implementation Record

## A. Module Overview
- **Purpose:** Local Windows/Docker MariaDB infrastructure, three-identity least-privilege database separation, fail-closed migration/test guards, backup/restore drills, and CI/CD workflows.
- **Approved Scope & Decisions:** `ADR-009` (FastAPI + Next.js + Docker MariaDB + `uv`/`pnpm`), `ADR-010`, `ADR-011`, `004-A-01`, `004-E-03` ([ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md)).

## B. Current Implementation Summary
- **Implemented:** Docker `mariadb:11.8.10` (`school-erp-mariadb` on `127.0.0.1:3306`, external volume `school-erp-mariadb-data`), 3 least-privilege DB accounts (`school_erp_app`, `school_erp_authority`, `school_erp_migrator`), fail-closed `EnvironmentClass` & disposable target guards (`FOUNDATION-RCA-002`), `infrastructure/invoke-disposable-migration.ps1` (`F-05` centralized disposable migration contract), `verify-environment.ps1` with `-RestoreCheck`, `e2e-environment.ps1` with optional `-SeedScript` (for disposable closure fixtures via `web/e2e/seed-closure.py`), `school_erp_dev` upgraded through Alembic `0028` (`SCHOOL-FOUNDATION-004-R2`, 15 December 2026), and candidate migration `0029` (`SCHOOL-FOUNDATION-005`, `65` tables, `29` permissions, `120` disposable grants, rehearsed in disposable MariaDB awaiting Product Owner persistent activation).
- **Incomplete / Pending:** Retirement of legacy `school_erp_test` (`0019`, 38 tables); startup `alembic_version` compatibility check in FastAPI; file-backed `SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED` check; hosted CI execution of latest commits.

## C. Capability-Level Status Matrix

| Capability | Database | Backend | Frontend | Unit Tests | Integration Tests | Browser Acceptance | Runtime Readiness | Owner Acceptance | Overall Status |
|---|---|---|---|---|---|---|---|---|---|
| MariaDB Container & Persistent Volume | IMPLEMENTED | N/A | N/A | N/A | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | ACCEPTED FOR DEFINED MILESTONE | **IMPLEMENTED** |
| 3-Identity Least-Privilege Grants | IMPLEMENTED | IMPLEMENTED | N/A | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | PENDING REVIEW | **IMPLEMENTED** |
| Disposable Verification (`verify-environment.ps1`) | IMPLEMENTED | IMPLEMENTED | N/A | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | ACCEPTED FOR DEFINED MILESTONE | **IMPLEMENTED** |
| Full-Stack Browser Acceptance Harness (`e2e-environment.ps1`) | IMPLEMENTED (disposable DB) | IMPLEMENTED | IMPLEMENTED (Playwright specs) | N/A | VERIFIED FOR TESTED SCOPE | VERIFIED FOR TESTED SCOPE (latest `18/18`, run `b580895d`; earlier `15/15`, run `d3ae30e9`) | DEV/TEST ONLY | ACCEPTED (dev scope, 2026-12-10) | **IMPLEMENTED** |
| `school_erp_dev` (`0025`) Schema & Integrity | IMPLEMENTED | IMPLEMENTED | N/A | N/A | VERIFIED FOR TESTED SCOPE | N/A | VERIFIED FOR TESTED SCOPE | ACCEPTED (`0022`–`0023`); `0024`–`0025` activated | **IMPLEMENTED** |
| Startup Schema Compatibility Check | N/A | NOT STARTED | N/A | NOT TESTED | NOT TESTED | N/A | BLOCKED | PENDING REVIEW | **NOT STARTED** |
| Legacy `school_erp_test` Retirement | PARTIALLY IMPLEMENTED | N/A | N/A | N/A | N/A | N/A | PENDING | PENDING REVIEW | **DEFERRED** |

## D. Database Implementation
- **Persistent `school_erp_dev`:** `alembic_version = 0024` (`PLATFORM-BACKEND-003-R1`, 13 December 2026), `46` tables (`CHECK 166`, `FOREIGN KEY 99`, `PRIMARY KEY 46`, `UNIQUE 54` verified in disposable `0024` drill), `45` table grants in `mysql.tables_priv`; `alembic check` clean. History: `0021` (`DB-MIGRATION-002`, 44 tables), `0022` (forward-only school invitation permission, School Foundation 002), `0023` (`support_access_grant.starts_at_explicit`, `PLATFORM-BACKEND-002-R3`), `0024` (`platform_operator_invitation` & `platform_operator_invitation_role`, `PLATFORM-BACKEND-003-R1`).
- **Persistent `school_erp_dev` (`0025`, activated 14 December 2026 under `PLATFORM-AUDIT-REMEDIATION-001`):** `0025_delivery_state_and_recovery_exec.py` (`down_revision = "0024"`) adds nullable `delivery_status` (`NULL` preserved for historical rows), `delivery_attempts`, `last_delivery_attempt_at`, and `last_delivery_error` to `platform_operator_invitation`; adds `outcome`, `executed_by_operator_id`, `executed_at`, `execution_expires_at`, `replacement_invitation_id` and updated CHECKs to `recovery_case`; updates `notification_obligation` `event_type` CHECK with `'RECOVERY_EXECUTED'`; updates `provision-database.ps1` `school_erp_authority` column-scoped `UPDATE` grants (`83` total table grants). Pre-migration backup (`school_erp_dev_pre_0025_20261214_104232.sql`, `267,482` bytes, SHA-256 `47C40CB48838619D7A51E7D123311112D05B19A9AE5E31CA9DDECB635069BCF9`, `RESTORE_OK=0024,2,3,5,46`) and post-migration backup (`school_erp_dev_post_0025_20261214_104327.sql`, `268,895` bytes, SHA-256 `F26340D4B26CA6AC679CCFF45575614F6A8274DF1214EA2337E22C1E19363831`, `POST_RESTORE_OK=0025,2,3,5,46`) verified in disposable MariaDB; `alembic check` clean; `school_erp_test` untouched at `0019`.
- **Repository `0024` (`PLAT-026`, 13 December 2026):** adds `platform_operator_invitation` and `platform_operator_invitation_role` (`46` tables at head) with `school_erp_authority` `INSERT`/`UPDATE` grants; downgrade refuses while invitation rows exist. Migration `0022` remains strictly forward-only (`school_0022_unapplied=confirmed` + `school_admin_targets=...` via `invoke-disposable-migration.ps1` for disposable environments).
- **Legacy `school_erp_test`:** Untouched at `0019`, `38` tables (includes `_t_scratch`, historical `INC-001` artifact). Retained read-only until separate retirement approval.
- **Database Identities & Grants:** Defined in `infrastructure/provision-database.ps1` (`$appWrites`, `$authorityWrites`, `school_erp_migrator`). `school_erp_app` and `school_erp_authority` have `SELECT` plus column-scoped `INSERT`/`UPDATE`, **zero `DELETE`**, zero DDL, and zero global admin privileges.
- **Privilege count distinction:** Disposable `verify-environment.ps1` environments grant `90` table privileges (freshly provisioned across `dev` + `test` schemas at `0025`), whereas persistent `school_erp_dev` + legacy `school_erp_test` hold `83` total table grants (`provision-database.ps1`, excluding the revoked `_t_scratch` grant on `school_erp_test`). Do not conflate disposable grant counts with persistent database privilege counts.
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
- **`PLATFORM-BACKEND-002-R3` (`0022` → `0023`, 2026-12-13, Product Owner authorized):**
  - Pre-migration backup: `C:\Users\amitk\AppData\Local\SchoolERP\backups\PLATFORM-BACKEND-002-R3\school_erp_dev_pre_0023_20261213_233538.sql` (`254,768` bytes, SHA-256 `4A82528404F9566ACB8807A6B0180C1BC4238C864BC19A9244F199FB8C936FD0`, `-- Dump completed on 2026-12-13 18:05:39`); restore-checked in `school-erp-verify-4d51ec07`.
  - Post-migration backup: `C:\Users\amitk\AppData\Local\SchoolERP\backups\PLATFORM-BACKEND-002-R3\school_erp_dev_post_0023_20261213_233824.sql` (`254,816` bytes, SHA-256 `705B280ECD127B4BDA586140A4728088B74AC8F58071D468A75F3E40465C986C`, `-- Dump completed on 2026-12-13 18:08:24`).
- **`PLATFORM-BACKEND-003-R1` (`0023` → `0024`, 2026-12-13, Product Owner authorized):**
  - Pre-migration backup: `C:\Users\amitk\AppData\Local\SchoolERP\backups\PLATFORM-BACKEND-003-R1\school_erp_dev_pre_0024_20261214_002755.sql` (`260,240` bytes, SHA-256 `8870E1832C6AFEA8DCA529CADB3AD31C24AA1B3A9063D46D851F88B1A5271DA8`, `-- Dump completed on 2026-12-13 18:57:56`); restore-checked in disposable MariaDB (`RESTORE_OK=0023,2,3`).
  - Post-migration backup: `C:\Users\amitk\AppData\Local\SchoolERP\backups\PLATFORM-BACKEND-003-R1\school_erp_dev_post_0024_20261214_002908.sql` (`265,496` bytes, SHA-256 `B839B8D7B25AC1737D50D1D51DE18EFA950532EC0834F7680826347CF7240A7C`, `-- Dump completed on 2026-12-13 18:59:08`).
- **`PLATFORM-COMPLETION-001` (+ `R1`, 2026-12-14, disposable only):**
  - Consolidated backend regression (`school-erp-verify-7db78710`): **`739` passed, `0` failed, `0` skipped** (`0024`, `alembic check` clean, backup/restore/restart drills verified).
  - Full-stack Turnstile Playwright + Edge E2E (`school-erp-verify-e2e-ab323b7a`): **`3/3` passed** (`38.6s`) after `operators.tsx` `reload()` fix (`28/28` Vitest `platform-admin.test.tsx`).
- **`FOUNDATION-REGRESSION-REMEDIATION-001` (2026-12-14, disposable only — accepted by Technical Architect for continued development):**
  - **Database baseline:** Revision remained `0025` (no new migration). Persistent `school_erp_dev` and `school_erp_test` were never mutated. All disposable `school-erp-verify` containers, networks, and volumes were cleaned up (`0` remaining).
  - **Historical full Backend run (prior to targeted test fixes):** `1,647` passed, `13` failed, `0` skipped (`662.66s`).
  - **Targeted test & harness fixes:** Added `invitations_sent` and `send_operator_invitation(...)` to `FakeEmailDeliveryAdapter` (`backend/tests/authn_support.py`) to satisfy the `@runtime_checkable` `EmailDeliveryAdapter` protocol while preserving missing-provider `503` negative tests; updated stale test assertions in `test_foundation_fix_002.py`, `test_sole_admin_recovery.py`, `test_suspension_review.py`, and `test_org_boundaries.py` (`25` `/api/v1/platform/...` routes added to `approved_additions`); added `-SeedScript` to `infrastructure/e2e-environment.ps1`.
  - **Focused post-fix Backend verification:** `311/311` across `test_authn_accounts`, `test_privacy_legal_001`, `test_org_boundaries`, `test_suspension_review`, and `test_foundation_fix_002`, plus `26/26` in `test_sole_admin_recovery.py` (`337/337` across all `6` affected files; `0025 (head)`, `alembic check` clean, `90` disposable table grants, `170` CHECK, `100` FK, `46` PK, `54` UNIQUE, backup/restore/restart drills verified). Prior security subset: `745/745`. (A fresh `1,660/1,660` full Backend run was not executed on the final source.)
- **`AUTHORITY-ALIGNMENT-001` & `AUTHORITY-ALIGNMENT-001-R1` (2026-12-15, disposable only):**
  - **Repository migration `0026` (`0026_authority_alignment_001.py`, `down_revision = "0025"`):** Adds `role.scope_type`/`school_id`, `role_assignment.is_governing_principal`, `school.timezone`, `workspace_context`, `campus_administrator`, and seeds `school_principal.manage` & `campus.manage_shared` (`48` tables, `175` CHECK, `108` FK, `48` PK, `56` UNIQUE, `94` disposable table grants across dev+test).
  - **Focused verification & populated `0025 -> 0026` rehearsal:** `AUTHORITY-ALIGNMENT-001` **`423/423`** (`school-erp-verify-26be94ad`, `116.22s`); `R1` **`297/297`** (`school-erp-verify-bc0640ed`, `42.15s`, `alembic check` clean, backup/restore/restart/damaged-backup drills); populated `0025 -> 0026` rehearsal (`school-erp-verify-rehearsal0026`) verified preserved IDs/counts, non-widened custom roles, `is_governing_principal = 0`, inherited `school.timezone`, least-privilege `school_erp_app`/`school_erp_authority` paths, backup/restore (`RESTORE_CHECK_OK`), and `downgrade` refusal when `0026` data exists.
- **`AUTHORITY-ALIGNMENT-001-R2` (`0025 -> 0026`, 2026-12-15, persistent `school_erp_dev`, Product Owner authorized):**
  - **Pre-migration backup:** `C:\Users\amitk\AppData\Local\SchoolERP\backups\AUTHORITY-ALIGNMENT-001-R2\school_erp_dev_pre_0026_20261215_120936.sql` (`263,329` bytes, SHA-256 `68B9644CC6CF75ADB7C3FB727C94AB706A33ABE2A04A73F9E60759A658F1F27F`); restore-verified (`0025,46,2,1,5,3,20,2`) in disposable `school-erp-verify-pre0026chk` (removed).
  - **Activation & dev-only grants:** `alembic upgrade 0026` as `school_erp_migrator` (`0025 -> 0026`), `alembic check` clean; `school_erp_dev`-only grants applied (`school.timezone` UPDATE for `school_erp_app`; `campus_administrator` & `workspace_context` INSERT/UPDATE for `school_erp_authority`); `school_erp_dev` now `48` tables, `22` permissions, `53` `role_permission` rows (new permissions granted only to `TENANT_SUPER_ADMIN`), `47` `school_erp_dev` table grants; `bad_role_scope=0`, `gov_principal_count=0`, `non_null_school_tz=0`; `school_erp_test` untouched at `0019` (`38` tables, `25` grants).
  - **Post-migration backup:** `C:\Users\amitk\AppData\Local\SchoolERP\backups\AUTHORITY-ALIGNMENT-001-R2\school_erp_dev_post_0026_20261215_121031.sql` (`269,274` bytes, SHA-256 `6028B05B374F3D3CCB5EE633028141E24556789B3F4168A3E3CB4AA55255F171`); restore-verified (`0026,48,2,1,5,3,22,53,2`) in disposable `school-erp-verify-post0026chk` (removed). All disposable containers/volumes cleaned up (`0` remaining).
- **`INDEPENDENT-AUTHORITY-REMEDIATION-001` & `R1` (`0027` candidate, 2026-12-15, disposable only):**
  - **Repository migration `0027` (`0027_workspace_context_integrity.py`, `down_revision = "0026"`):** Adds `uq_auth_session_user_id` on `auth_session (user_id, id)`, `fk_workspace_context_user_session` on `workspace_context (user_id, session_id) -> auth_session (user_id, id)`, and `ix_workspace_context_status_expires` (`status`, `expires_at`) on `workspace_context`. School-owned role assignment scope remains enforced at the application layer (`authz/service.py` `assign_role`, `members.py` `invite_member_for_user`/`accept_invitation`) rather than a DB constraint.
  - **Verification:** **`322/322`** (`school-erp-verify-36f9af88`, `91.84s`) + **`33/33`** (`40.04s`, overlapping `R1` runs) focused disposable MariaDB (`0027 (head)`, `alembic check` clean, `94` grants, backup/restore/restart drills) + populated `0026 -> 0027` rehearsal (`school-erp-verify-rehearsal0027`, `VERIFY_0027_OK`, `RESTORE_0027_OK`, `DOWNGRADE_UPGRADE_0027_OK`). All disposable containers/volumes cleaned up (`0` remaining).
- **`INDEPENDENT-AUTHORITY-REMEDIATION-001-R2` (`0026 -> 0027`, 2026-12-15, persistent `school_erp_dev`, Product Owner authorized):**
  - **Pre-migration backup:** `C:\Users\amitk\AppData\Local\SchoolERP\backups\INDEPENDENT-AUTHORITY-REMEDIATION-001-R2\school_erp_dev_pre_0027_20261215_135247.sql` (`269,274` bytes, SHA-256 `4CF44C0598F3CC6522E137FFFE2492155BE54B095A9C3FA1405E07BECA7B45AC`); restore-verified (`0026,48,2,1,5,3,22,53,2,102,0,0`) in disposable `school-erp-verify-pre0027chk` (removed).
  - **Activation & integrity verification:** `alembic upgrade 0027` as `school_erp_migrator` (`0026 -> 0027`), `alembic check` clean; no privilege changes required (`47` `school_erp_dev` table grants preserved: `school_erp_app` `9`, `school_erp_authority` `38`); `school_erp_dev` now `48` tables (`CHECK:175, FOREIGN KEY:109, PRIMARY KEY:48, UNIQUE:57`), `22` permissions, `53` `role_permission` rows; `uq_auth_session_user_id=1`, `fk_workspace_context_user_session=1`, `ix_workspace_context_status_expires=2`; preserved counts (`organization=2, school=1, campus=0, school_campus_assignment=0, user_account=5, organization_membership=2, role=3, role_assignment=2, auth_session=102, workspace_context=0, campus_administrator=0, platform_operator=3, audit_event=15, platform_audit_event=198, mismatched_ws_ctx=0`); read-only `school_erp_app` & `school_erp_authority` compatibility checks passed; `school_erp_test` untouched at `0019` (`38` tables, `25` grants).
  - **Post-migration backup:** `C:\Users\amitk\AppData\Local\SchoolERP\backups\INDEPENDENT-AUTHORITY-REMEDIATION-001-R2\school_erp_dev_post_0027_20261215_135431.sql` (`269,600` bytes, SHA-256 `631FCBEDDE27118A6664316C23245779B06A3A2CB986007F0C9D9269E1ECFD12`); restore-verified (`0027,48,2,1,5,3,22,53,2,102,0,0,1`) in disposable `school-erp-verify-post0027chk` (removed). All disposable containers/volumes cleaned up (`0` remaining).
- **`SCHOOL-FOUNDATION-004` & `R1` (`0028`, 2026-12-15, disposable verification):**
  - **Repository migration `0028` (`0028_academic_foundation.py`, `down_revision = "0027"`):** Adds `12` tables (`academic_board`, `academic_template`, `academic_template_version`, `school_academic_config`, `academic_year`, `academic_term`, `academic_calendar_entry`, `academic_department`, `academic_stream` [with `department_name_snapshot`], `academic_level`, `academic_class` [with `department_name_snapshot`], `academic_section`), seeds `3` starter boards/templates (`CBSE`, `CISCE`, `GSEB`, non-certified) and `3` School-applicable permissions (`academic.view`, `academic.manage`, `academic_calendar.manage`, granted only to `TENANT_SUPER_ADMIN`), guards `downgrade()` across all `9` School-created academic tables and custom role grants, and adds least-privilege `school_erp_app` grants in `infrastructure/provision-database.ps1` (`60` total tables, `25` permissions, `112` disposable table grants across dev+test, `CHECK:211, FK:130, PK:60, UNIQUE:76`).
  - **Verification:** **`646/646`** focused disposable MariaDB (`school-erp-verify-2c85f7e7`, `15.26s` pytest, `0028 (head)`, `alembic check` clean, backup/restore/restart/damaged-backup drills verified; prior `254/254` unit/structural + `665/665` broader run before R1 edits) + extended populated `0027 -> 0028` rehearsal (`school-erp-verify-reh0028r1`, `AC09_POPULATED_0027_TO_0028_OK`, `AC08_DOWNGRADE_REFUSAL_OK`, `AC08_DOWNGRADE_REUPGRADE_OK`). All disposable containers/volumes cleaned up (`0` remaining).
- **`SCHOOL-FOUNDATION-004-R2` (`0027 -> 0028`, 2026-12-15, persistent `school_erp_dev`, Product Owner authorized):**
  - **Pre-migration backup:** `C:\Users\amitk\AppData\Local\SchoolERP\backups\SCHOOL-FOUNDATION-004-R2\school_erp_dev_pre_0028_20261215_150426.sql` (`544,536` bytes, SHA-256 `343C4FA6CD1A15097817058095BDB8DD0EB1D1FA6B157E44982E21845C9BFFE9`); restore-verified (`0027,48,2,1,5,3,22,53,2,102,0,15`) in disposable `school-erp-verify-pre0028chk` (removed).
  - **Activation & dev-only privilege reconciliation:** `alembic upgrade 0028` as `school_erp_migrator` (`0027 -> 0028`), `alembic check` clean; applied `school_erp_dev`-only `school_erp_app` `INSERT, UPDATE (...)` grants on the `9` mutable School academic tables (`56` `school_erp_dev` grants total; `academic_board`/`academic_template`/`academic_template_version` read-only; `0` `DELETE` grants); `school_erp_dev` now `60` tables (`CHECK:211, FOREIGN KEY:130, PRIMARY KEY:60, UNIQUE:76`), `25` permissions, `59` `role_permission` rows, `academic_board=3`, `academic_template=3`, `academic_template_version=3`, `0` School academic sample rows; read-only `school_erp_app` & `school_erp_authority` compatibility checks passed; `school_erp_test` untouched at `0019` (`38` tables, `25` grants).
  - **Post-migration backup:** `C:\Users\amitk\AppData\Local\SchoolERP\backups\SCHOOL-FOUNDATION-004-R2\school_erp_dev_post_0028_20261215_150541.sql` (`633,488` bytes, SHA-256 `83ED70EDDBE8C6CE736B9014B9090398F191A77800B6EFD9262649D1F8443F3F`); restore-verified (`0028,60,2,1,5,3,25,59,2,102,3,3,3,15`) in disposable `school-erp-verify-post0028chk` (removed). All disposable containers/volumes cleaned up (`0` remaining).

- **`SCHOOL-FOUNDATION-005` (`0029`, 2026-12-15) — CANDIDATE, NOT ACTIVATED:**
  - Repository migration `0029_school_foundation_completion.py` (`down_revision = "0028"`) adds `5` tables: `policy_definition`, `policy_version`, `school_setting`, `approval_policy_rule`, `academic_progression_rule`.
  - It also adds `4` permissions (`academic_progression.manage`, `policy.view`, `policy.manage`, `approval_policy.manage`), granted only to system roles. That makes `65` candidate tables and `29` candidate permissions.
  - Agent-reported disposable verification and populated `0028 -> 0029` rehearsal, including downgrade refusal. Details: [SCHOOL-FOUNDATION.md](SCHOOL-FOUNDATION.md).
  - **`SCHOOL-FOUNDATION-005-R1` (2026-12-15):** targeted `SCH-015` closure in `backend/app/authz/access.py` and `backend/tests/test_school_foundation_005.py`. Focused disposable verification: **`4` passed / `0` failed / `0` skipped**, `10.71s` pytest, environment `school-erp-verify-68c65d3d`. Candidate `0029` `alembic check` clean. Disposable backup, restore, restart and damaged-backup drills verified. Environment removed. No persistent database mutation and no migration activation.
  - **Activation is held under `MIG-02`:** `0029` and every later School Foundation candidate stay unactivated until the expanded School Foundation Database and Backend milestone (Stage 6) is accepted. They are then activated together under the `MIG-03` preconditions ([ENGINEERING-STANDARDS.md §6A](../ENGINEERING-STANDARDS.md#6a-database-migration-lifecycle--milestone-based-persistent-activation-product-scope-revision-001-approved-15-december-2026)).
  - Persistent `school_erp_dev` remains at `0028` (`60` tables, `25` permissions, `59` `role_permission`, `56` grants). Legacy `school_erp_test` is untouched at `0019`.
- **Revision states (`MIG-04`, as of 15 December 2026):**

| State | Value |
|---|---|
| Repository migration head | `0029` |
| Latest verified candidate revision | `0029` (complete-chain disposable verification, `SCHOOL-FOUNDATION-005` / `R1`) |
| Persistent `school_erp_dev` revision | `0028` |
| Legacy `school_erp_test` revision | `0019` |
| Accepted implementation scope | Through `SCHOOL-FOUNDATION-004`, plus the `SCH-015` technical closure |
| Persistently activated implementation scope | Through `0028` |

- **Future schema (`PRODUCT-SCOPE-REVISION-001`):** the expanded Foundation (`SCH-021`–`035`, `TRUST-015`–`019`) will add further individual candidate revisions, one or more per assignment, each verified on the complete disposable chain. They are activated together per milestone (`MIG-01`). MariaDB DDL is not transactional, so recovery relies on the verified pre-migration backup ([ENGINEERING-STANDARDS.md §6A.5](../ENGINEERING-STANDARDS.md#6a5-controlled-recovery)). Conceptual entities: [CP004-INTEGRATED-DATA-DESIGN.md](../CP004-INTEGRATED-DATA-DESIGN.md#expanded-foundation-conceptual-capabilities-15-december-2026-product-scope-revision-001) (proposed, not approved schemas).

### 16 December 2026 — candidate chain `0029`–`0035`

This subsection supersedes the 15 December revision-state table above.

| State | Value |
|---|---|
| Repository migration head / latest verified candidate | `0035` |
| Persistent `school_erp_dev` | `0028` (unchanged) |
| Legacy `school_erp_test` | Recorded at `0019`; not queried on 16 December |

| Revision | Adds | New tables | Permissions after |
|---|---|---:|---:|
| `0029` | Policies, settings, approval rules, progression | 5 | 29 |
| `0030` | Regulatory profile, affiliations, committees | 6 | 34 |
| `0031` | Private documents, branding, numbering | 7 | 42 |
| `0032` | Mediums, subjects, curriculum, patterns, shifts | 8 | 42 |
| `0033` | Facilities, associations, capacity | 6 | 43 |
| `0034` | Rollover and import history | 2 | 43 |
| `0035` | `authorization_clock` with triggers refusing lower values and deletion | 1 | 43 |

On an upgraded copy of `school_erp_dev`: `95` tables, permissions `25` → `43`, `role_permission` `59` → `95` (Trust Super Administrator roles only).

- **`DB-REHEARSAL-0035`:** backup `school_erp_dev_pre_0029_20261216_192637.sql` (`316,949` bytes, SHA-256 `1E63AE30D97D1D64042DAB6808F42D12E836FA4CBD6B314F1F7DE7077B8A4773`), held in `D:\School-ERP-Verification-Evidence\DB-REHEARSAL-0035\backup\` (restricted; contains development account data). Source unchanged; restored copy identical; `0029`–`0035` applied; upgraded and fresh schemas matched (`3,009` structural lines); `alembic check` clean; post-upgrade backup restored. Limits: `33` of `60` source tables were empty; restore onto a server without the migrator account was not tested.
- **`DB-GRANTS-0035`:** `activation-dev-only-grants.sql` (`92` statements, SHA-256 `A68A7BDBF51620B278BE664D8A2FCBF84E406506BDA569AFE28CB50C25D86E94`). Step A: `CREATE, TRIGGER` on `authorization_clock` for the migrator. Step B: `91` application/authority grants. Additive, `school_erp_dev` only, idempotent, no grant option, matches `provision-database.ps1`. The baseline came from a `0028` copy, not the live server.
- **Downgrade safety:** `0029`–`0034` refuse to drop tables holding data or custom-role grants (existing test); starter policy definitions are dropped unguarded; a multi-step downgrade can stop part-way. `0035` now refuses once the clock holds history, which on `school_erp_dev` is immediately after activation. **Recovery from a failed or unwanted activation is restore from backup.**
- **`0035` corrections:** rehearsal repeated from the same backup: downgrade to `0034` and `0028` refused with nothing changed; `26`/`26` checks; `0` application-schema differences from a fresh install; reload returned an identical `0028` copy. Only `0035` differs from the previously rehearsed migration files. Evidence: `WITNESS-DOWNGRADE-CORRECTION-0035\`.
- **Activation:** technically rehearsed; **blocked** on the §6A.4 preconditions. Runbook: [ENGINEERING-STANDARDS.md](../ENGINEERING-STANDARDS.md) §6A.8.

### 16 December 2026 — `0029`–`0035` activated on `school_erp_dev`

This supersedes the earlier revision-state tables and the "blocked" activation entry above. Authority: `MIG-EXCEPTION-0035` ([ARCHITECTURE-DECISIONS.md](../ARCHITECTURE-DECISIONS.md)). Baseline `d30d033`.

| Item | Result |
|---|---|
| Persistent `school_erp_dev` | **`0035`** |
| Preflight | Revision `0028`; migration files match the rehearsal; no other connection; `436` privilege rows equal to the baseline; data identical to the rehearsal source |
| Execution | Grant step A, then `0029` to `0035` one revision at a time, then grant step B (`313` privilege rows added, none revoked, equal to the rehearsed result) |
| Schema | `95` tables, `43` permissions, `95` `role_permission` rows; structure identical to the rehearsed `0035`; `alembic check` clean |
| Data | Every `0028` row in `59` tables present column for column (`alembic_version` excluded); `36` new grants, all Tenant Super Admin |
| Clock | One row, both marks equal to the newest role assignment's creation; both triggers present; lowering either mark and deleting the row refused |
| Legacy `school_erp_test`, application code, services | Not touched |
| Not performed | Application sign-in and permission checks (no application was started) |

Backups (restricted folder `D:\School-ERP-Verification-Evidence\DB-ACTIVATION-0035\backup\`):

| File | Bytes | SHA-256 | Restore check |
|---|---:|---|---|
| `school_erp_dev_pre_0029_20261216_215645.sql` (`0028`) | `316949` | `5B32CEB7C6DCE88EB892AD17F76A52A8D67C104A52384053FD7BD71E99870490` | Identical to source |
| `school_erp_dev_post_0035_20261216_215953.sql` (`0035`) | `440450` | `72545B533AD2B4817F95656BE294AF3C7797D25B53E6371373F2179D89D49D89` | Identical to source |

Logs: `DB-ACTIVATION-0035\preflight\` and `\execute\`. After restoring the `0035` backup, run `python -m app.authz.clock_admin recover` before serving.

### 17 December 2026 — `0036` activated on `school_erp_dev`

Authority: Product Owner instruction of 17 December 2026 (acceptance of `SCH-014`/`SCH-027`, controlled activation of `0036`). Revision `0036` (`0036_approval_precedence_and_historical_records.py`, SHA-256 `D93F5B26F5C99A9A1C5B88FD6EE86B872C1CE379EECDACCCC50B9D2067E4A23C`); migrations `0001`–`0035` untouched. Evidence: `D:\School-ERP-Verification-Evidence\DB-ACTIVATION-0036\`.

| Item | Result |
|---|---|
| Persistent `school_erp_dev` | **`0036`** (`95` tables, `43` permissions, `95` `role_permission`: unchanged) |
| Preflight | Revision `0035`; no other connection; pre-migration backup restored on a throwaway MariaDB with `0` differences over `3,200` snapshot lines; source unchanged during the backup |
| Execution | `alembic upgrade 0036` through the persistent-migration guard, one revision, no grant step |
| Schema | Exactly `16` structure lines added (`is_mandatory`, `policy_rule_id`, `is_historical` and `historical_reason` on two tables, one unique key, one foreign key, three checks); nothing removed or altered; `alembic check`: no new operations |
| Data | Row counts identical in all `95` tables; only `alembic_version` changed in checksum; the four altered tables were empty (`approval_policy_rule`, `approval_request`, `school_working_pattern`, `school_shift`), so no existing rule became mandatory and no request carries a rule |
| Privileges | `0` privilege rows changed; no grant option; no column or table-wide `UPDATE` on the new columns (insert-only for the application account) |
| Legacy `school_erp_test`, application code, services | Not touched; the persistent container was not restarted |
| Not performed | Application sign-in and permission checks (no application was started); no backend regression (earlier evidence reused) |

Two script defects in the verification step (a malformed assertion, then a check matching the unrelated `policy_version.is_mandatory`) stopped the verification after the upgrade had succeeded; the upgrade was not repeated and a verification-only script was run instead (`verify-run.log`, `alembic-check-run.log`).

Backups (restricted folder `...\DB-ACTIVATION-0036\backup\`):

| File | Bytes | SHA-256 | Restore check |
|---|---:|---|---|
| `school_erp_dev_pre_0036_20261217_091140.sql` (`0035`) | `443282` | `E3D50243DFD98D54BD57392EB3CCF720196BB49E6C42F1465FFA04013C8D2502` | Identical to source |
| `school_erp_dev_post_0036_20261217_091305.sql` (`0036`) | `444425` | `6F7DB52607181C4342D4016A3B1730D3DCA739DE616E60F1B04FC4C76419D3F6` | Identical to source; every `0035` row present column for column (`94` tables) |

After restoring a backup taken at `0035` or `0036`, run `python -m app.authz.clock_admin recover` before serving. Recovery from a failed activation remains restore from the pre-migration backup (§6A.5, §6A.8).

### 17 December 2026 — `0037`–`0041` activated on `school_erp_dev` (Trust Foundation Database and Backend closure)

Authority: Product Owner instruction of 17 December 2026 (acceptance of `TRUST-015`–`TRUST-019` as candidates; activation of `0037`–`0041` on `school_erp_dev` only). Migrations `0001`–`0036` untouched. Evidence: `D:\School-ERP-Verification-Evidence\DB-ACTIVATION-0041\` (`rehearsal\`, `preflight\`, `execute\`, `backup\`, `activation-dev-only-grants-0041.sql`).

| Item | Result |
|---|---|
| Persistent `school_erp_dev` | **`0041`**: `97` tables (`+2`: `organization_legal_profile`, `institutional_document_validity`), `55` permissions (`+12`), `119` `role_permission` rows (`+24`, all Trust Super Administrator grants) |
| Rehearsal | Fresh pre-activation backup restored on a disposable MariaDB (`3,216` snapshot lines, `0` differences), then `0037`–`0041` applied to a copy holding the **live** privileges. Upgraded schema = fresh install of the current source (`0` structural differences over columns, indexes, constraints, checks, triggers); `alembic check` clean on both; every `0036` row survives column for column (`94` tables, `28` non-empty); product-seeded templates and School branding rows preserved |
| Privilege requirement proven | Without grant step A, `0040` is refused (`TRIGGER command denied`) and, because MariaDB DDL is not transactional, leaves a half-applied `0040` schema at revision `0039`; the recovery is restore from backup (§6A.8), so **step A must precede `0040`** |
| Grants (`activation-dev-only-grants-0041.sql`, SHA-256 `E56B07A3FD0D40F60C1DE558CF89F4FD29DA224F1F2C7F3971D71FFBCD6B8E94`) | Step A: migrator `CREATE, TRIGGER` on `academic_template` and `academic_template_version` (`2` statements, before `0040`). Step B: `12` application-account statements (column-scoped `UPDATE` on the new and extended tables and columns; `INSERT` on `academic_template`, `academic_template_version`, `institutional_document_validity`, `organization_legal_profile`), after `0041`. Additive, `school_erp_dev` only, no grant option, nothing on `school_erp_test`; the complete provisioning script was **not** rerun against the persistent server. Result: `43` privilege rows added, `0` revoked; the copy holds every privilege of a fresh install; no `UPDATE` on template identity columns; the application account holds no DDL or `TRIGGER` |
| Execution | Preflight (no other connection; data and privileges identical to the rehearsed source; migration files `0001`–`0035` untouched), step A, then `0037`, `0038`, `0039`, `0040`, `0041` one revision at a time through the persistent-migration guard (each confirmed in `alembic_version`), then step B. No failure |
| Schema | Structure identical to the rehearsed `0041` (`195` lines added; the `14` altered lines are the intended widenings: `BRAND_LOGO` and Trust categories in `ck_institutional_document_category`, nullable `academic_template.board_id`, `uq_academic_template_code` replaced by the scoped key, nullable `school_id`/`document_version_id` on `institutional_document_link`, the template-version status check); both template guard triggers present; `alembic check`: no new operations |
| Data | Row counts of the `94` pre-existing tables unchanged except `permission` and `role_permission`; the post-activation backup contains every `0036` row column for column |
| Downgrade safeguards (rehearsed on the copy) | `0041` refuses while a Trust branding profile exists; succeeds on data-free `0041`; `0040` refuses while a Trust template exists. Recovery from an unwanted activation remains restore from backup |
| Legacy `school_erp_test`, application code, services | Not touched; the persistent container was not restarted; no application was started |
| Not performed | Full backend regression (not authorized); Frontend. Application sign-in on `0041` was verified afterwards on a disposable restore of the post-activation backup (`SIGNIN-VERIFY-0041`, `15/15`) |

Backups (restricted folder `...\DB-ACTIVATION-0041\backup\`):

| File | Bytes | SHA-256 | Restore check |
|---|---:|---|---|
| `school_erp_dev_pre_0037_20261217_150233.sql` (`0036`) | `444425` | `A9E71EA6FFCC5411AA13C8DB83AD3DFFD0B090A97F1AA1FBAD4EFF105CFCB9F8` | Identical to source |
| `school_erp_dev_post_0041_20261217_152455.sql` (`0041`) | `467058` | `B8793B6771CD9639FAED55608A295D7068640AEE0D356B960915A042BD4DBC95` | Identical to source (`3,401` snapshot lines); every `0036` row present |

Disposable resources were removed (no `school-erp-verify-*` containers, volumes, networks or work folders remain).

### 17 December 2026 — candidate `0041` (`TRUST-019`), activated the same day (see above)

Repository head `0041` (`0041_trust_branding_identity.py`); persistent `school_erp_dev` activated at `0041` (see the activation record above). Adds `secondary_display_name`, `tagline`, `accent_color_hex` to `institutional_branding_profile`, admits `BRAND_LOGO` among Trust document categories, and seeds `trust_branding.view`/`.manage` (`53` to `55`; Trust Super Administrator only). `infrastructure/provision-database.ps1` extends the branding UPDATE column list. No new grant step beyond `0040`'s. Downgrade refuses while Trust branding, new-column data, Trust logo documents or custom grants exist. See [TRUST-FOUNDATION.md](TRUST-FOUNDATION.md) §B6.

### 17 December 2026 — candidate `0040` (`TRUST-018`), not activated

Repository head `0040` (`0040_trust_template_ownership.py`); persistent `school_erp_dev` stays at `0036`, with `0037`–`0039` unactivated. Adds Trust ownership and a draft lifecycle to `academic_template` and `academic_template_version`, two guard triggers, and permissions `trust_template.view`/`.manage` (`51` to `53`). **Activation prerequisite:** the migration account needs `CREATE, TRIGGER` on `academic_template` and `academic_template_version` (added to `infrastructure/provision-database.ps1`; existing persistent databases take the two table-scoped grants from the activation grant file before `0040`; never rerun the unmodified provisioning script against a persistent server). Downgrade refuses while Trust templates, non-seed versions, drafts or custom grants exist. See [TRUST-FOUNDATION.md](TRUST-FOUNDATION.md) §B5.

### 17 December 2026 — candidate `0039` (`TRUST-017`), not activated

Repository head `0039` (`0039_trust_document_register.py`); persistent `school_erp_dev` stays at `0036`, with `0037` and `0038` also unactivated. Extends `institutional_document` and `institutional_document_link` at Trust scope, adds the append-only `institutional_document_validity` table, and permissions `trust_document.view`/`.manage`/`.download` (`48` to `51`; Trust Super Administrator only). `infrastructure/provision-database.ps1` adds the insert-only grant for the history table and the two descriptive columns to the document UPDATE list. Two foreign-key names are explicit and short (`fk_inst_doc_validity_org`, `fk_inst_doc_validity_user`) because the convention-generated names exceed MariaDB's 64-character identifier limit (found by the first disposable run). Downgrade refuses while Trust documents, no-file documents, Trust links, history rows or custom grants exist. Verified on a disposable environment: full chain, constraints, grants, clean setup, backup restore and restart.

### 17 December 2026 — candidate `0038` (`TRUST-016`), not activated

Repository head `0038` (`0038_trust_governance_register.py`); persistent `school_erp_dev` stays at `0036`, with `0037` also unactivated. Additive columns and checks on `institutional_body`, `institutional_person` and `institutional_appointment`; permissions `trust_governance.view`/`.manage` (`46` to `48`). `infrastructure/provision-database.ps1` extends the column-scoped UPDATE lists for the administrative columns only. Downgrade refuses while Trust-scope records, new body types, added-column data or custom-role grants exist. See [TRUST-FOUNDATION.md](TRUST-FOUNDATION.md) §B3.

### 17 December 2026 — candidate `0037` (`TRUST-015`), not activated

Repository head `0037` (`0037_trust_legal_entity_profile.py`); persistent `school_erp_dev` stays at `0036`. Adds `organization_legal_profile`, three identifier types, and permissions `trust_legal.view`/`.manage`/`.verify` (`43` to `46`; Trust Super Administrator only). `infrastructure/provision-database.ps1` grants insert on the new table and update on supersession and verification columns only (content is insert-only). When activated it needs no separate grant step. Downgrade refuses while profile rows, the added identifier types or custom-role grants exist. Verified on disposable MariaDB (fresh install, populated chain, downgrade refusal, `alembic check`, privilege map): see [TRUST-FOUNDATION.md](TRUST-FOUNDATION.md) §B2.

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
- **Last Updated:** 2026-12-17 | **Last Activity:** `0037`–`0041` activated on `school_erp_dev` (`TRUST-FOUNDATION-CLOSURE-001`), then runtime sign-in verified on a disposable restore (`SIGNIN-VERIFY-0041`); earlier: `0036` (17 December) and `0029`–`0035` (16 December, `MIG-EXCEPTION-0035`) (earlier sections are dated history) | **Baseline:** `397de05` + uncommitted | **Workstream:** Infrastructure & Database
