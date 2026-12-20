# Development Workflow — single stream on `main` (LAPTOP-SWITCH-001)

**Status:** current operating procedure from 20 December 2026 (Product Owner decision, `LAPTOP-SWITCH-001`). The file keeps its earlier name so that links stay valid. It replaces the two-workstream procedure of `INT-12`, which remains in Git history. Operating rules: [`AGENTS.md`](../AGENTS.md#single-stream-development--product-owner-decision-20-december-2026-laptop-switch-001).

## 1. Model

| | Current |
|---|---|
| Laptop | One at a time |
| Directory and branch | `D:\School-ERP\Main`, `main` |
| Student branch and worktree | `feature/student-foundation`, `D:\School-ERP\Student`: merged into `main`, preserved for now, not worked in |
| Migration identifiers | One sequence: `0044`, `0045`, … |
| Web / API | `http://localhost:3000` / port 8000 |

`D:\School-ERP` also holds `Backups\`, `Verification-Evidence\` and `POC\PQC\`, outside any Git working directory.

Moving to another laptop is a controlled transfer: source through GitHub; database, configuration and local state through an encrypted, checksummed archive; restore-verified before use. Only the destination's database is authoritative afterwards. The Development Session Manager is not used.

## 2. Databases

| | Authoritative | Sandbox |
|---|---|---|
| Database | `school_erp_dev` | `school_erp_main_sandbox` |
| Container | `school-erp-mariadb` | `school-erp-verify-sandbox-main` |
| Address | `127.0.0.1:3306` | `127.0.0.1:3310` |
| Secrets and settings | `%LOCALAPPDATA%\SchoolERP` | `%USERPROFILE%\.school-erp\sandboxes\main` |
| Lifecycle | Persistent | On demand, recreatable |
| Data | Integrated development data | Synthetic only |

Sandboxes are never a source of truth, and data is never copied into them from the authoritative database. Automated tests create their own throwaway databases (`infrastructure/verify-environment.ps1`, `infrastructure/e2e-environment.ps1`). The Student sandbox of `INT-12` is retired from use and not yet removed.

```powershell
powershell -ExecutionPolicy Bypass -File infrastructure\sandbox.ps1 start
```

```powershell
powershell -ExecutionPolicy Bypass -File infrastructure\sandbox.ps1 stop
```

Other actions: `status`, `up` (database only), `run <command>` (for example `run alembic revision --rev-id 0044 -m "..."`) and `reset -Force`. `start` creates, provisions, migrates and seeds on first use; `up` applies new migrations later. The synthetic sign-in details are written to `test-login.txt` in the sandbox's settings folder.

### Authoritative database

Manage it with `docker start` / `docker stop school-erp-mariadb`; do not recreate it. Activation needs the Product Owner's approval, a restore-verified backup and the procedure of the activation runbook. Never `alembic downgrade`.

## 3. Migration numbering and graph rules

Alembic runs migrations by `down_revision` links, never by number.

- **New revisions:** the next four-digit number starting at `0044`, whatever the module, with the previous number as its only parent. A gap, a branch, a merge revision or a new descending identifier is refused. `0900`-`0988` are not available.
- **Historical revisions** are never edited: `0001`-`0035` (common history), `0036`-`0041` and `0043` (School and Trust), `0999`-`0989` (Student Foundation) and the merge revision `0042`.
- There is exactly one head.

`backend/app/db/migration_graph.py` enforces this (read-only); `backend/tests/test_migration_graph.py` covers it. The graph states `parallel` and the `acer` / `asus` labels remain only to describe the historical revisions. `migrations/env.py` refuses to migrate a persistent database from a graph that is not `single`.

## 4. Schema preflight

```powershell
cd backend
uv run --frozen --env-file <app.env> python -m app.db.schema_preflight [--allow-behind]
```

Read-only. It never migrates or repairs. Exit codes: `0` CURRENT, `2` BEHIND, `3` FOREIGN (the database records a revision this checkout does not contain, normally an out-of-date checkout: update `main`), `4` UNVERSIONED, `5` GRAPH (this checkout's graph is invalid).

## 5. Database privileges

`infrastructure/provision-database.ps1` keeps the shared per-table grant lists; further tables are declared in `infrastructure/grants/<name>.ps1` fragments (see `infrastructure/grants/README.md`). `backend/tests/test_db_privileges.py` enumerates the expected grants per table.

## 6. OpenAPI contract

`web/tests/contract/openapi.json` is a generated snapshot used by `web/tests/contract/api-contract.test.ts`. Regenerate it in the change that alters the API:
`cd backend; uv run --frozen python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=1, sort_keys=True))" > ../web/tests/contract/openapi.json`

`web/tests/contract/uncovered-operations.json` lists published operations with no frontend client yet: **202** at this consolidation, **188** after `SCH-FE-028-030`, **163** after `SCH-FE-025-035-026`, **160** after `SCH-FE-026-BG1` (579 published operations). Entries are removed when a client is added.

Every new test file must be listed once in `infrastructure/ci-backend-shards.json`.

## Long runs: bounded execution and monitoring (updated 20 December 2026)

Start long runs with `infrastructure/bounded-run.ps1` and inspect them with `-Status <runId>`. Background commands, parallel isolated test shards, waiting and completion monitoring are allowed (superseding the revoked `EXECUTION-CONTROL-003` prohibition), with reasonable deadlines, accurate progress reporting, stall detection, owned-process cancellation and cleanup after success, failure or timeout. The rule is in [AGENTS.md](../AGENTS.md), testing efficiency policy, point 11.
