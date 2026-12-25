# School ERP — CI/CD Foundation

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

> **Policy (`GOV-CICD-001`, 25 December 2026):** the mandatory developer-testing, CI and deployment rules and the CI failure register are in [`CI-CD-INSTRUCTIONS.md`](CI-CD-INSTRUCTIONS.md). This document describes how the workflows are built.

This document describes the GitHub Actions CI foundation for `amanextech/school-erp`.
No automated merging or deployment is configured.

## Implementation status

For current implementation, verification, and blocker status, see [docs/completed-work/PROJECT-STATUS.md](completed-work/PROJECT-STATUS.md). (Historical 10 December 2026 foundation checkpoint snapshots were superseded by the permanent engineering knowledge base under `docs/completed-work/`.)

## 1. Fast CI, Full CI and Recovery CI

| Aspect | Fast CI (`fast-ci.yml`) | Full CI (`full-ci.yml`) | Recovery CI (`recovery-ci.yml`) |
| --- | --- | --- | --- |
| Purpose | Day-to-day health | Milestones, merges to `main`, releases | Recovery qualification |
| Triggers | `push` to `feature/**`, manual | Pull request to `main`, manual | Manual only |
| Frontend | typegen, TypeScript, ESLint, Vitest (contract, design system, components), build | The same | None |
| Backend | Partition and unit job, API contract check, one `smoke` database job | Partition and unit job, API contract check, six database shards (all tests) | One job: rehearsals, clock recovery, backup and restore drills |
| Migration head | `alembic check` and migration graph | The same, plus migration tests | `alembic check` before and after restore |
| Outcome | `Fast CI Outcome` | `Full CI Outcome` | The single job |

`integration/**` has no push trigger. An integration branch is qualified by dispatching Full CI on it (§12). `workflow_dispatch` for a workflow that is not yet on `main` (Recovery CI) is offered by GitHub only once the file is on `main`.

## 2. Fast CI Change Detection

- **Initial feature-branch push** (`before` is all zeros): fetches `origin/main` and diffs against `git merge-base origin/main <sha>`.
- **Single or multi-commit push:** diffs `git diff --name-only <before> <sha>` across all commits in the push (with full checkout history `fetch-depth: 0`).
- **Fallback:** if a diff cannot be resolved safely, both `frontend` and `backend` run.
- **Documentation-only changes:** neither `frontend` nor `backend` builds run; `Fast CI Outcome` explicitly notes that application builds and tests were intentionally skipped and **not** verified.

## 3. Toolchain Versions

The following versions are recorded in the approved CI foundation documentation. Verify them against the tracked workflow files when making future CI changes:

- **Runner OS:** `ubuntu-latest`
- **Node.js:** `26.14.0`
- **pnpm:** `12.30.1`
- **Python:** `3.13.18`
- **uv:** `0.13.12`
- **GitHub Actions:** `actions/checkout@v7`, `pnpm/action-setup@v6`, `actions/setup-node@v7`, `astral-sh/setup-uv@v10.4.2` (all running on Node.js 24)

## 4. Exact Checks Performed

### Frontend (`web/`)
1. `pnpm install --frozen-lockfile` — verifies `pnpm-lock.yaml` consistency and installs dependencies reproducibly.
2. `pnpm exec next typegen` — generates `.next/types` and `.next/dev/types` (required on clean checkouts for Next.js route/layout types such as `LayoutProps` before running `tsc`).
3. `pnpm exec tsc --noEmit` — TypeScript type checking.
4. `pnpm lint` — ESLint validation (`eslint-config-next`).
4a. `pnpm exec vitest run` — contract, design-system and component tests (Fast and Full CI).
5. `pnpm build` — Next.js production build.

### Backend (`backend-verification.yml`, called by both workflows)
1. **Partition and unit checks:** `python3 infrastructure/ci_shards.py` (every test file in exactly one shard), `uv sync --frozen`, Python 3.13.18, core imports, `uv pip check`, then `uv run --frozen pytest` without a database (database tests skip).
2. **Database tests:** each job runs `infrastructure/verify-environment.ps1 -SkipRecoveryDrills` with its own disposable `mariadb:11.8.10`: provision, migrate, grant, check there is no network root account, `alembic check`, then its test files (any skip fails the run). Full CI runs the six shards; Fast CI runs the `smoke` selection.
3. **API contract:** `infrastructure/ci_contract.py` fails if `web/tests/contract/openapi.json` differs from what the application serves.
4. **Recovery CI:** the same script without the switch, on the `recovery` selection, then backup, restore and compare, in-place recovery, restart and damaged-backup rejection. Synthetic data only; nothing is uploaded.

**External provider tests** (`external_provider` marker, currently the three Cloudflare Siteverify checks) are deselected everywhere unless `SCHOOL_ERP_TURNSTILE_PROVIDER_TEST=1`. No workflow sets it. Run them by hand before releasing a change to bot protection: from `backend/`, set the variable and run `uv run pytest tests/test_turnstile_provider.py`.

## 5. Caching Strategy

- **Frontend:** `actions/setup-node@v7` with `cache: 'pnpm'` and `cache-dependency-path: 'web/pnpm-lock.yaml'`.
- **Backend:** `astral-sh/setup-uv@v10.4.2` with `enable-cache: true` and `cache-dependency-glob: 'backend/uv.lock'`.

## 6. GitHub Actions Permissions & Security

- Workflow-level and job-level permissions are restricted to `permissions: contents: read`.
- No write permissions, SSH access, VPS credentials, database credentials, or deployment steps exist.
- Pull-request workflows cannot access privileged deployment secrets.
- **Free Secret-Scanning Option (for later approval):** Use the open-source `gitleaks` CLI locally (e.g., via pre-commit) or in CI via a commit-SHA-pinned workflow step if approved by the project owner, without using paid GitHub Advanced Security services or uploading repository contents to external services.

## 7. Timeouts

- `detect-changes`, outcome jobs: 5 minutes
- `frontend`: 15 minutes
- backend `checks`: 10 minutes
- each database job: 35 minutes (hosted run `50443848524`: shards took about 4 to 15 minutes of pytest)
- Recovery CI: 30 minutes (not yet measured)

## 8. Running Equivalent Checks Locally

These are the commands, not the routine. A full local test run needs Product Owner approval ([`CI-CD-INSTRUCTIONS.md` §2](CI-CD-INSTRUCTIONS.md#2-developer-testing-policy)); GitHub runs the comprehensive regression.

### Frontend (from `D:\School-ERP\web`)
```powershell
pnpm install --frozen-lockfile
pnpm exec next typegen
pnpm exec tsc --noEmit
pnpm lint
pnpm build
```

### Backend (from `D:\School-ERP\backend`)
```powershell
uv sync --frozen
uv run --frozen python -c "import sys; print(sys.version); assert sys.version.startswith('3.13.18')"
uv run --frozen python -c "import fastapi, uvicorn, pydantic; print(fastapi.__version__, uvicorn.__version__, pydantic.__version__)"
uv pip check
uv run --frozen pytest
```

Database verification, from `D:\School-ERP` (needs Docker):

```powershell
.\infrastructure\verify-environment.ps1
```

## 9. Identifying Failures: Runner vs. Application

- **Runner / Infrastructure Failures:** Errors during `actions/checkout`, `setup-node`, `setup-uv`, cache restore/save, network timeouts fetching from `registry.npmjs.org` or `pypi.org`, or runner setup failures before project commands execute.
- **Application / Code Failures:** Non-zero exit codes in `pnpm install --frozen-lockfile`, `tsc --noEmit`, `pnpm lint`, `pnpm build`, `uv sync --frozen`, `uv pip check`, missing locked `pytest` when tests exist, `pytest` test failures, or a failed MariaDB verification step (which prints the last MariaDB log lines).

## 10. Known Limitations

- **Historical limitation, superseded as of 10 December 2026:** a FastAPI application entrypoint now exists; current CI must be inspected to establish whether live API smoke tests are included.
- **Updated 10 December 2026:** frontend Vitest exists (283 tests reportedly passed locally). The workflows inspected in GIT-AUDIT-001 did not run Vitest; CI coverage enhancement remains pending authorization. E2E browser checks are separate from Vitest.
- **Historical hosted-runner limitation (recheck on GitHub before claiming closure):** the step was added on 2026-12-07 (Foundation 2B), extended by Foundation 2C, and verified only on a Windows developer machine with Windows PowerShell 5.1; `pwsh` on Linux has not been exercised. Hosted execution on Linux is pending Git authorization.
- **Hosted CI execution evidence:** The Checkpoint 002 record reports six successful checks and PR #1 merged to `main` at `0d21041` on 2026-12-07. This documentation-only update has not independently retrieved GitHub-hosted run logs or rerun CI. Future changes require fresh, run-specific verification.

## 11. GitHub CI Status and Future Validation

**Established foundation:** Checkpoint 002 records PR #1 merged to `main` at `0d21041` on 2026-12-07 and six successful checks. Fast CI and Full CI workflow files were reported tracked locally. These are recorded checkpoint results, not newly executed tests.

**For future authorized changes:**

1. On an authorized push to an approved `feature/**` branch, confirm Fast CI triggers and inspect its outcome, including intentional skips on documentation-only changes.
2. On an authorized pull request targeting `main`, confirm Full CI executes independent frontend and backend verification jobs, and inspect the actual job logs and summaries.
3. When needed, verify `workflow_dispatch` from the default branch using the GitHub Actions interface or authorized GitHub CLI commands.
4. Check actual workflow files before changing pinned action versions, toolchain versions, caching parameters or permissions. This document alone is not proof of the current workflow configuration.
5. Never equate an earlier successful workflow run with validation of subsequent code changes. No automatic merging or deployment is authorized.

---

## Checkpoint 004-F — Future migration CI acceptance (documentation only)

**Historical checkpoint note, superseded by later workflow changes:** Earlier reviewers reported that Fast CI path detection may not include `database/`, and that workflows lacked MariaDB migration/integration verification. The newer workflow description in Section 4 includes MariaDB verification; inspect tracked YAML and hosted evidence before claiming that it runs correctly in CI. This note is a **requirement for a future separately authorized CI change**, not evidence that the workflows were modified.

Before accepting M1A migrations, ensure `backend/` and relevant `database/` changes trigger validation, exercise MariaDB 11.8 compatibility, tenant/school composite key constraints, access-denial tests, migration rehearsal and restore/forward-repair procedures. Preserve existing Fast/Full CI obligations; no workflow changes or Git writes are included in this documentation alignment.

**Update, 2026-12-07 (Foundation 2B):** the workflow change described above has been made locally under separate authorization (§4 item 5). It is not committed and has not run on GitHub.

## CI reconciliation — 10 December 2026

The current workflow definitions have not been independently executed in this documentation pass. Claude GIT-AUDIT-001 reported missing frontend Vitest in Fast/Full CI and a potential compatibility concern for the new per-run disposable-identity harness on Linux. **GIT-RECON-001 (completed):** the tracked workflows do not run Vitest, and the per-run disposable-identity harness has not yet been exercised by `pwsh` on a hosted Linux runner; both remain open and any workflow change needs separate authorization. Antigravity's `school-erp-verify-7a1fdff0` report (1,203 passed) was confirmed as a local Windows run against the current source. Do not claim a hosted run passed without its run ID and logs.

---

## 12. INT-09-B: sharded backend verification (19 December 2026, `RISK-009`)

**Status: written and validated locally; not yet run on GitHub.**

### Previous configuration
One backend job (20-minute limit) ran pytest without a database and then every test against one disposable MariaDB. Fast CI omitted Vitest. Full CI had no outcome job.

Hosted history: the `feature/student-foundation` pushes all failed, before any time limit. Two causes read from the logs: a unit assertion on the permission count (`111 == 43`, not present on the integrated source) and, on Linux, `Missing database configuration` during the first disposable migration. The second is attributed to `pwsh` on .NET 9 leaving variables set but empty, which `uv --env-file` does not override; `verify-environment.ps1` and `invoke-disposable-migration.ps1` now remove them. This is not yet confirmed on a Linux runner.

### Partition
`infrastructure/ci-backend-shards.json` lists 117 test files, 2581 collected tests. A new or renamed test file fails the `checks` job until it is listed. Files within a shard run in alphabetical order. Migration, grant and schema tests stay together.

| Shard | Files | Tests | Tests with measured time | Estimated pytest minutes |
| --- | --- | --- | --- | --- |
| `migrations-privileges` (also runs recovery drills) | 24 | 1173 | 75 | 11.6 |
| `application-1` | 12 | 366 | 49 | 11.6 |
| `application-2` | 22 | 237 | 189 | 11.6 |
| `application-3` | 23 | 224 | 125 | 11.6 |
| `application-4` | 17 | 193 | 161 | 11.6 |
| `application-5` | 20 | 388 | 258 | 11.6 |

Times come from the `INT-08`, `INT-08-R1` and `INT-09` JUnit reports. Tests without a report are estimated (2 s each; 0.2 s for `test_db_privileges`, 0.1 s for unit files). Rebalance from the `--durations=40` output of the first hosted run.

- **`migrations-privileges`:** `test_db_connection` (5), `test_db_migrations` (35), `test_db_privileges` (946), `test_db_safety` (17), `test_db_transactions` (4), `test_foundation_fix_002` (17), `test_migration_graph` (18), `test_org_campus_api` (2), `test_org_schema` (13), `test_platform_batch4_004` (2), `test_query_budget_health001` (2), `test_remediation_001_migration_rehearsal` (1), `test_residual_003_migrations` (10), `test_sch_fe_013_r1` (12), `test_sch_fe_013_r2` (15), `test_sch_fe_018_r1` (7), `test_sch_policy_001` (4), `test_school_0022_candidate` (4), `test_school_foundation_008_r1` (3), `test_school_foundation_009` (3), `test_security_foundation_001` (22), `test_sole_admin_recovery` (26), `test_student_academic_ops_r1` (3), `test_student_migrations` (2)
- **`application-1`:** `test_access_identity` (11), `test_auth_sec_002_unit` (8), `test_authorization_clock_concurrency` (10), `test_org_boundaries` (247), `test_org_organization` (13), `test_platform_audit_remediation_001` (10), `test_residual_003_remediation` (20), `test_residual_003_runtime_proof` (14), `test_route_security_structural` (7), `test_sch027_history_integrity` (9), `test_school_foundation_006` (3), `test_student_academic_ops` (14)
- **`application-2`:** `test_access_platform` (21), `test_authn_unit` (16), `test_authority_alignment_001` (10), `test_org_isolation` (14), `test_org_school` (11), `test_platform_batch2_002` (5), `test_platform_cli_unit` (5), `test_sch015_authorization_boundaries` (7), `test_sch_fe_011_r1` (7), `test_school_foundation_002_unit` (8), `test_school_foundation_006_unit` (2), `test_school_foundation_007_r2` (1), `test_school_foundation_007_unit` (7), `test_school_foundation_009_unit` (2), `test_school_foundation_010` (3), `test_school_permissions` (14), `test_school_remediation_unit` (10), `test_sec_foundation_001_unit` (69), `test_student_lifecycle` (14), `test_trust019_branding` (5), `test_trust_api_unit` (6), `test_turnstile_provider` (0)
- **`application-3`:** `test_audit_retention` (5), `test_auth_context` (9), `test_config` (7), `test_consolidated_remediation_001` (6), `test_delivery_capture_unit` (15), `test_foundation_closure_002` (18), `test_platform_batch3_003` (4), `test_platform_operations_001` (7), `test_residual_002_governance_documents` (10), `test_sch024_curriculum_hierarchy` (17), `test_sch_fe_024_r1` (5), `test_sch_policy_002` (7), `test_school_foundation_003_unit` (10), `test_school_foundation_005` (5), `test_school_foundation_005_unit` (5), `test_school_foundation_008` (2), `test_school_foundation_008_unit` (3), `test_school_foundation_010_r1` (4), `test_school_foundation_010_unit` (2), `test_student_governance` (29), `test_student_relationships` (13), `test_students_foundation` (16), `test_trust_api` (25)
- **`application-4`:** `test_auth_maintenance` (3), `test_delegation_lifecycle` (22), `test_foundation_fix_001` (25), `test_org_campus` (8), `test_platform_completion_001_be` (2), `test_platform_owner_invariant` (24), `test_residual_002_takeover_verification` (6), `test_sch014_approval_precedence` (7), `test_school_foundation_007_r1` (4), `test_school_foundation_009_r1` (3), `test_session_concurrency_rel001` (4), `test_student_register` (15), `test_student_reporting` (16), `test_suspension_review` (20), `test_trust016_governance_register` (14), `test_trust017_documents` (13), `test_trust018_templates` (7)
- **`application-5`:** `test_academic_foundation` (5), `test_academic_foundation_unit` (3), `test_access_escalation` (33), `test_access_roles` (34), `test_access_support` (34), `test_audit_records` (29), `test_authn_accounts` (20), `test_authn_db` (9), `test_authorization_clock_regression` (33), `test_delegated_authority` (25), `test_emergency_suspension` (29), `test_org_assignments` (21), `test_platform_account_001` (5), `test_privacy_legal_001` (24), `test_privacy_legal_001_unit` (28), `test_sch027_historical_calendar` (14), `test_school_foundation_007` (5), `test_signout_concurrency_risk011` (3), `test_student_enrollment` (10), `test_trust015_legal_entity` (24)

### Browser journeys
No workflow requires them, and `INT-09-B` added none. They are run with `infrastructure/e2e-environment.ps1`. Specs share seeded accounts and state: run one spec file per stack. `dashboard-workspaces`, trust activation, `progression` and `school-ist` failed in shared runs and passed alone. `auth` with `seed-workspaces` and `lifecycle` with `seed-workspaces` were verified in `INT-09-R3`.

### Hosted qualification procedure
Needs Product Owner authorization for each Git write.
1. Commit on `integration/foundation-baseline` (it completes the pending merge) and push the branch. No workflow starts from this push.
2. `gh workflow run full-ci.yml --ref integration/foundation-baseline`
3. `gh run list --workflow full-ci.yml --branch integration/foundation-baseline`, then `gh run watch <run-id>`.
4. Accept only if `Full CI Outcome` succeeds: frontend, `checks` and all six shards. Record the run ID, shard durations and test counts, then close `RISK-009`.

---

## 13. INT-09-C-R1: first hosted qualification and simplification (19 December 2026)

Run `50443848524` (commit `0e945cf`, 17 min 14 s) failed. §12's recovery drill in a Full CI shard is superseded by §1.

| Finding | Kind | Cause | Correction |
| --- | --- | --- | --- |
| `CI-F01` launcher test | Test defect | Expected a `\` path separator | Accepts either separator; checks the whole argument |
| `CI-F02` administrator recovery | Test defect (timing) | Role dated with the database clock, which may be ahead of the authorization mark by up to 1 s, so it had not yet started. Reproduced locally | Fixture role dated one minute earlier; safeguard unchanged |
| `CI-F03` Turnstile skips | CI infrastructure | Opt-in tests counted as skipped database tests | Deselected unless opted in |
| `CI-F04` junction test | Test defect | Called `cmd` on Linux | Junction on Windows, symbolic link elsewhere |
| `CI-F05` dump "incomplete" | CI infrastructure (probable) | `Get-Content -Tail 1` check failed under `pwsh`; the dump command had succeeded | Reads the last line with .NET and compares the copy's size. **Unconfirmed on Linux** until Recovery CI runs |

In that run the frontend stopped at Vitest, so the production build has not yet run on Linux.
