# School ERP — CI/CD Foundation

This document describes the GitHub Actions CI foundation for `amanextech/school-erp`.
No automated merging or deployment is configured.

## 1. Fast CI vs. Full CI

| Aspect | Fast CI (`.github/workflows/fast-ci.yml`) | Full CI (`.github/workflows/full-ci.yml`) |
| --- | --- | --- |
| Purpose | Rapid feedback on `feature/**` branch pushes | Complete independent verification before merging to `main` |
| Triggers | `push` to `feature/**`, `workflow_dispatch` | `pull_request` targeting `main`, `workflow_dispatch` |
| Scope | Path-filtered (`web/**`, `backend/**`); runs both on shared/CI config changes (`.github/**`, `.gitattributes`, `.gitignore`) or manual dispatch; skips application builds on docs-only changes | Always runs both `frontend` and `backend` jobs in parallel regardless of changed paths |
| Concurrency | `fast-ci-${{ github.ref }}` (`cancel-in-progress: true`) | `full-ci-${{ github.event.pull_request.number \|\| github.ref }}` (`cancel-in-progress: true`) |
| Reporting | `Fast CI Outcome` summary job distinguishing Passed, Failed, and Intentionally Skipped | Independent job pass/fail + dynamic `$GITHUB_STEP_SUMMARY` tables (`Passed`, `Failed`, `Skipped`, `Not implemented`) |

## 2. Fast CI Change Detection

- **Initial feature-branch push** (`before` is all zeros): fetches `origin/main` and diffs against `git merge-base origin/main <sha>`.
- **Single or multi-commit push:** diffs `git diff --name-only <before> <sha>` across all commits in the push (with full checkout history `fetch-depth: 0`).
- **Fallback:** if a diff cannot be resolved safely, both `frontend` and `backend` run.
- **Documentation-only changes:** neither `frontend` nor `backend` builds run; `Fast CI Outcome` explicitly notes that application builds and tests were intentionally skipped and **not** verified.

## 3. Toolchain Versions

All versions are explicitly pinned in both workflows:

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
4. Conditional test suite — when `backend/tests/` contains `test_*.py` or `*_test.py` files, CI verifies `pytest` is explicitly declared and locked in `backend/pyproject.toml` and `backend/uv.lock` (failing clearly if missing) and runs `uv run --frozen pytest`; otherwise reports `Not implemented`.

## 5. Caching Strategy

- **Frontend:** `actions/setup-node@v4` with `cache: 'pnpm'` and `cache-dependency-path: 'web/pnpm-lock.yaml'`.
- **Backend:** `astral-sh/setup-uv@v5` with `enable-cache: true` and `cache-dependency-glob: 'backend/uv.lock'`.

## 6. GitHub Actions Permissions & Security

- Workflow-level and job-level permissions are restricted to `permissions: contents: read`.
- No write permissions, SSH access, VPS credentials, database credentials, or deployment steps exist.
- Pull-request workflows cannot access privileged deployment secrets.
- **Free Secret-Scanning Option (for later approval):** Use the open-source `gitleaks` CLI locally (e.g., via pre-commit) or in CI via a commit-SHA-pinned workflow step if approved by the project owner, without using paid GitHub Advanced Security services or uploading repository contents to external services.

## 7. Timeouts

- `detect-changes` & `ci-summary` (Fast CI): `5` minutes
- `frontend`: `15` minutes
- `backend`: `10` minutes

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
```

## 9. Identifying Failures: Runner vs. Application

- **Runner / Infrastructure Failures:** Errors during `actions/checkout`, `setup-node`, `setup-uv`, cache restore/save, network timeouts fetching from `registry.npmjs.org` or `pypi.org`, or runner setup failures before project commands execute.
- **Application / Code Failures:** Non-zero exit codes in `pnpm install --frozen-lockfile`, `tsc --noEmit`, `pnpm lint`, `pnpm build`, `uv sync --frozen`, `uv pip check`, missing locked `pytest` when tests exist, or `pytest` test failures.

## 10. Known Limitations

- **No backend application entrypoint or test suite yet:** Permanent FastAPI app smoke tests and `pytest` unit/integration tests cannot run until implemented.
- **No frontend unit or E2E test suite yet:** Only type-checking, linting, and production build are executed.
- **No database migration checks:** MariaDB is not provisioned in CI yet because no schema/migrations exist.
- **GitHub-hosted execution unverified locally:** Workflows are validated locally with `actionlint` and equivalent local commands, but actual GitHub runner execution can only be verified after an authorized push.

## 11. GitHub Validation Plan (After Authorized Push)

1. **Fast CI on feature-branch push:** After the project owner commits and pushes `feature/ci-cd-foundation`, confirm **Fast CI** triggers automatically on `push` to `feature/**`.
2. **Full CI via Pull Request:** Open a pull request targeting `main` to test **Full CI**, confirming independent `Frontend Full Verification` and `Backend Full Verification` checks and dynamic `$GITHUB_STEP_SUMMARY` tables.
3. **Manual `workflow_dispatch` testing:** Once the workflows are present on the default branch (`main`), test manual `workflow_dispatch` execution from the GitHub Actions UI (`Actions -> Fast CI / Full CI -> Run workflow`).
4. **Governance:** No workflow merges or deploys automatically; branch protection and merges remain under project-owner control.
