# School ERP — CI/CD Foundation

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

This document describes the GitHub Actions CI foundation for `amanextech/school-erp`.
No automated merging or deployment is configured.

## Implementation status — 10 December 2026 (report-based update)

| Area | Reported evidence and disposition |
|---|---|
| Authentication Framework AUTH-001–021 | Backend and frontend foundation development complete; username/password, email OTP and mobile OTP; no standalone TOTP/MFA; fresh reauthentication. |
| Trust Foundation TRUST-001–014 | Foundation implemented, including standalone-school onboarding, school scopes, support grants, approvals infrastructure, verified-email administrator invitation; **no production approval policies registered yet**. |
| Database schema | Repository Alembic head `0020`; **persistent** `school_erp_dev` last reported at `0005`, `school_erp_test` at `0019`. Neither is to be automatically upgraded, reset or downgraded. |
| Latest backend qualification | Antigravity FOUNDATION-RCA-002 reported **1,203 passed, 0 failed, 0 skipped** in disposable verification `school-erp-verify-7a1fdff0`, plus migration check and backup/restore/restart/damaged-backup drills. Claude's GIT-AUDIT-001 questioned evidence coverage; **GIT-RECON-001 reconciled it** (the run started after the last source edit and covered the current source). |
| Latest frontend qualification | Claude reported **283/283 Vitest**, successful TypeScript, ESLint and Next.js build during FOUNDATION-UI-REGRESSION-001. No hosted CI confirmation of these latest changes. |
| Database safeguards | RCA-002 introduced environment classification, per-run disposable identity, unique disposable DB names and guarded migrations; safety negative tests reportedly passed. Persistent migration remains an explicit owner-controlled operation. |
| Risk / incident | RISK-001 and RISK-002-B historical intermittent failures remain **OPEN** with test diagnostics; RISK-002-A error 123 is **explained** concurrency contention; RISK-003 invitation path resolved; INC-001 unauthorized migration is recorded with preventive controls, not undone. |
| Git / release | Claude GIT-AUDIT-001 reported **157 outstanding files** (82 modified, 75 untracked), no staged changes, on `main` at `b504a3d`. GIT-RECON-001 and GIT-FINAL-FIX-001 completed (160 paths after documentation consolidation); the Product Owner authorized a direct-to-`main` foundation checkpoint (GIT-CHECKPOINT-001). No deployment authorization. |
| Next activity | Foundation Git checkpoint on `main` (GIT-CHECKPOINT-001); development-machine migration starts only after verified backups and inventory. Admissions, Students and Fees remain planned, not delivered. |

## 1. Fast CI vs. Full CI

| Aspect | Fast CI (`.github/workflows/fast-ci.yml`) | Full CI (`.github/workflows/full-ci.yml`) |
| --- | --- | --- |
| Purpose | Rapid feedback on `feature/**` branch pushes | Complete independent verification before merging to `main` |
| Triggers | `push` to `feature/**`, `workflow_dispatch` | `pull_request` targeting `main`, `workflow_dispatch` |
| Scope | Path-filtered (`web/**`; `backend/**`, `infrastructure/**`, `database/**`); runs both on shared/CI config changes (`.github/**`, `.gitattributes`, `.gitignore`) or manual dispatch; skips application builds on docs-only changes | Always runs both `frontend` and `backend` jobs in parallel regardless of changed paths |
| Concurrency | `fast-ci-${{ github.ref }}` (`cancel-in-progress: true`) | `full-ci-${{ github.event.pull_request.number \|\| github.ref }}` (`cancel-in-progress: true`) |
| Reporting | `Fast CI Outcome` summary job distinguishing Passed, Failed, and Intentionally Skipped | Independent job pass/fail + dynamic `$GITHUB_STEP_SUMMARY` tables (`Passed`, `Failed`, `Skipped`, `Not implemented`) |

## 2. Fast CI Change Detection

- **Initial feature-branch push** (`before` is all zeros): fetches `origin/main` and diffs against `git merge-base origin/main <sha>`.
- **Single or multi-commit push:** diffs `git diff --name-only <before> <sha>` across all commits in the push (with full checkout history `fetch-depth: 0`).
- **Fallback:** if a diff cannot be resolved safely, both `frontend` and `backend` run.
- **Documentation-only changes:** neither `frontend` nor `backend` builds run; `Fast CI Outcome` explicitly notes that application builds and tests were intentionally skipped and **not** verified.

## 3. Toolchain Versions

The following versions are recorded in the approved CI foundation documentation. Verify them against the tracked workflow files when making future CI changes:

- **Runner OS:** `ubuntu-latest`
- **Node.js:** `26.14.0`
- **pnpm:** `12.8.1`
- **Python:** `3.13.18`
- **uv:** `0.13.12`
- **GitHub Actions:** `actions/checkout@v7`, `pnpm/action-setup@v6`, `actions/setup-node@v7`, `astral-sh/setup-uv@v10.4.2` (all running on Node.js 24)

## 4. Exact Checks Performed

### Frontend (`web/`)
1. `pnpm install --frozen-lockfile` — verifies `pnpm-lock.yaml` consistency and installs dependencies reproducibly.
2. `pnpm exec next typegen` — generates `.next/types` and `.next/dev/types` (required on clean checkouts for Next.js route/layout types such as `LayoutProps` before running `tsc`).
3. `pnpm exec tsc --noEmit` — TypeScript type checking.
4. `pnpm lint` — ESLint validation (`eslint-config-next`).
5. `pnpm build` — Next.js production build.

### Backend (`backend/`)
1. `uv sync --frozen` — verifies `uv.lock` consistency and installs Python dependencies reproducibly.
2. Python version check — asserts `sys.version.startswith('3.13.18')`.
3. Core import & dependency check — imports `fastapi`, `uvicorn`, `pydantic` and runs `uv pip check`.
4. Conditional test suite — when `backend/tests/` contains `test_*.py` or `*_test.py` files, CI verifies `pytest` is explicitly declared and locked in `backend/pyproject.toml` and `backend/uv.lock` (failing clearly if missing) and runs `uv run --frozen pytest`; otherwise reports `Not implemented`. Database tests are skipped in this step.
5. MariaDB verification — `infrastructure/verify-environment.ps1` (`pwsh`) starts a disposable `mariadb:11.8.10` container on the runner with run-specific credentials, provisions, migrates, applies grants, confirms there is no network root account, runs **every** test (any skip fails the run), checks model/schema drift, backs up and restores synthetic data, restarts, confirms a damaged backup is rejected, and removes the container. It never connects to a local, staging or production database.

## 5. Caching Strategy

- **Frontend:** `actions/setup-node@v7` with `cache: 'pnpm'` and `cache-dependency-path: 'web/pnpm-lock.yaml'`.
- **Backend:** `astral-sh/setup-uv@v10.4.2` with `enable-cache: true` and `cache-dependency-glob: 'backend/uv.lock'`.

## 6. GitHub Actions Permissions & Security

- Workflow-level and job-level permissions are restricted to `permissions: contents: read`.
- No write permissions, SSH access, VPS credentials, database credentials, or deployment steps exist.
- Pull-request workflows cannot access privileged deployment secrets.
- **Free Secret-Scanning Option (for later approval):** Use the open-source `gitleaks` CLI locally (e.g., via pre-commit) or in CI via a commit-SHA-pinned workflow step if approved by the project owner, without using paid GitHub Advanced Security services or uploading repository contents to external services.

## 7. Timeouts

- `detect-changes` & `ci-summary` (Fast CI): `5` minutes
- `frontend`: `15` minutes
- `backend`: `20` minutes

## 8. Running Equivalent Checks Locally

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
