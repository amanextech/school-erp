# Parallel Workstreams — Main and Student on Acer (INT-12)

**Status:** current operating procedure from 19 December 2026 (Product Owner decisions, `INT-12`). It replaces the Acer/ASUS procedure of `PAR-003`, which remains in Git history. Operating rules: [`AGENTS.md`](../AGENTS.md#parallel-development-on-acer--product-owner-decision-19-december-2026-int-12).

## 1. Model

| | Main | Student |
|---|---|---|
| Directory | `D:\School-ERP\Main` | `D:\School-ERP\Student` |
| Git | `main` | `feature/student-foundation` (linked worktree) |
| Account and IDE | Personal Claude account, Claude IDE | Second Claude account, Antigravity IDE |
| Work | Trust and School Foundation, Platform Administration, shared infrastructure, academic and institutional structures | Student identity and admission, guardians, enrollment, lifecycle, registers, reporting and governance, backend and frontend |
| Migration identifiers | `0043`, `0044`, … ascending | `0988`, `0987`, … descending |
| Web / API / database port | 3000 / 8000 / 3310 | 3001 / 8001 / 3311 |
| Browser address | `http://localhost:3000` | `http://127.0.0.1:3001` |

The School Foundation activity split recorded after `INT-07` (some `SCH` activities assigned to ASUS) is superseded: School Foundation belongs to Main.

`D:\School-ERP` also holds `Backups\`, `Verification-Evidence\` and `POC\PQC\`. None of them is inside a Git working directory.

## 2. Databases

| | Authoritative | Main sandbox | Student sandbox |
|---|---|---|---|
| Database | `school_erp_dev` | `school_erp_main_sandbox` | `school_erp_student_sandbox` |
| Container | `school-erp-mariadb` | `school-erp-verify-sandbox-main` | `school-erp-verify-sandbox-student` |
| Address | `127.0.0.1:3306` | `127.0.0.1:3310` | `127.0.0.1:3311` |
| Secrets and settings | `%LOCALAPPDATA%\SchoolERP` | `%USERPROFILE%\.school-erp\sandboxes\main` | `…\sandboxes\student` |
| Lifecycle | Persistent | On demand, recreatable | On demand, recreatable |
| Data | Integrated development data | Synthetic only | Synthetic only |

All three run MariaDB 11.8.10. Port 3307 is taken by another MySQL server on this machine. Sandboxes are never a source of truth, and data is never copied into them from the authoritative database. Automated tests still create their own throwaway databases (`infrastructure/verify-environment.ps1`).

### Start and stop

Run from the workstream's directory:

```powershell
powershell -ExecutionPolicy Bypass -File infrastructure\sandbox.ps1 start
```

```powershell
powershell -ExecutionPolicy Bypass -File infrastructure\sandbox.ps1 stop
```

Other actions: `status`, `up` (database only), `run <command>` (any backend command against the sandbox, for example `run alembic revision --rev-id 0043 -m "..."`), and `reset -Force`. `start` creates, provisions, migrates and seeds on first use; `up` applies new migrations later. The synthetic sign-in details are written to `test-login.txt` in the sandbox's settings folder. Until this script is committed and merged into the Student branch, run Main's copy with `-Workstream Student`.

### What keeps them apart

- Separate servers, volumes, networks and generated passwords: a sandbox account is refused by the other two servers.
- The script discards every inherited `SCHOOL_ERP_*` variable and refuses unless host, port, database name and the container's published port all match its own sandbox.
- Sandboxes are classed `disposable_verification`, so the existing guards apply; test tooling already refuses port 3306 and the persistent database names, and persistent migration needs the approval variables.
- Each sandbox has its own temporary directory (and so its own document storage), logs and authorization-clock witness.
- Cookies ignore ports, so Main is used at `localhost` and Student at `127.0.0.1`. Keep the authoritative application in a separate browser profile when it is running.

This is separation between tools, not between Windows users: both IDEs run as the same user and could read the authoritative settings files. The rule that they must not is part of `AGENTS.md`.

The browser-test environment (`infrastructure/e2e-environment.ps1`, ports 3323/8011/3011) and the mock previews in `.claude/launch.json` (8099/3200/3210) have fixed ports: only one workstream can run each at a time.

### Authoritative database

Its container, volume and settings are unchanged by `INT-12`. Manage it with `docker start` / `docker stop school-erp-mariadb`; do not recreate it. Activation needs the Product Owner's approval, a restore-verified backup and the steps used in `INT-11`: provision, `alembic upgrade head`, provision again, `alembic check`. Never `alembic downgrade`.

## 3. Migration numbering and graph rules

Alembic runs migrations by `down_revision` links, never by number. Numbers only identify the owner:

- `0001`–`0035`: historical, activated, never edited. Tests that mean a historical revision name it explicitly (for example `upgrade "0035"`).
- `0036`–`0899`: Main, ascending; the next is `0043`. `0900`–`0999`: Student, descending; the next is `0988`. The code and graph messages still call these ranges `acer` and `asus`; the names mean Main and Student.
- A revision may depend on the integrated history (up to `0042`, or a later merge revision) and on its own range. Depending directly on the other range's unintegrated revision is an **invalid graph**.
- There is one approved head for `school_erp_dev`. If both workstreams add revisions on the same head, a reviewed merge revision (numbered in the Main range) reconciles them; activated history is never rewritten.

`backend/app/db/migration_graph.py` classifies the graph (read-only):

| State | Meaning | Tooling behaviour |
|---|---|---|
| `single` | one head (normal on either branch, and after integration) | `upgrade head` works; tests use the graph's head |
| `parallel` | exactly one head per workstream, both descending from `0035` — legitimate only on an integration branch before the merge revision | `upgrade head` is refused by Alembic and by `single_head()` (ambiguous target); name revisions explicitly or `upgrade heads` on a **disposable** database only |
| `invalid` | two heads in one workstream, a head not descending from `0035`, an identifier outside both ranges, a cross-workstream dependency | refused everywhere |

**Persistent database:** `migrations/env.py` refuses to migrate a persistent database from a graph that is not `single`, even if `heads` is named explicitly and all persistent-approval variables are set. Parallel heads are never applied to a persistent database until a reviewed merge revision exists. `upgrade head` is not changed to `upgrade heads`.

**Tests:** `HEAD` in `tests/test_db_migrations.py` is now computed from the graph (single head required), so adding migrations does not require editing that constant. Historical assertions that mean `0035` (the `0035` rehearsal/downgrade-refusal tests, `BASELINE`) are unchanged. `tests/test_migration_graph.py` covers the four required cases: historical lineage, current workstream head, legitimate parallel heads, invalid heads.

## 4. Schema preflight

```powershell
cd backend
uv run --frozen --env-file <app.env> python -m app.db.schema_preflight [--allow-behind]
```

Read-only (`SELECT version_num FROM alembic_version` with the application account). It never migrates or repairs. Exit codes: `0` CURRENT, `2` BEHIND (an upgrade is pending), `3` FOREIGN (the database records a revision this checkout does not contain, e.g. the other workstream's — expected during parallel development, **not corruption**), `4` UNVERSIONED, `5` GRAPH (this checkout's own graph is invalid/ambiguous). It is a developer command, not an application startup dependency; startup enforcement was not shown to be necessary.

## 5. Database privileges

`infrastructure/provision-database.ps1` keeps the shared per-table grant lists. Additional tables are declared in **`infrastructure/grants/<name>.ps1`** fragments (see `infrastructure/grants/README.md`), loaded automatically; a duplicate table is refused. Student Foundation will add `infrastructure/grants/student.ps1` with its own tables, so it does not edit the shared lists that Acer edits. No Student grants exist yet and no persistent grant was changed by PAR-003. `backend/tests/test_db_privileges.py` already enumerates expected grants per table; the Student batch must extend its expectations for the tables it adds (see §7).

## 6. OpenAPI contract ownership

- `web/tests/contract/openapi.json` is consumed only by the frontend test `web/tests/contract/api-contract.test.ts` (client calls must match the document). It is a generated snapshot and belongs to **Acer** with the rest of `web/`. ASUS does not modify it.
- Backend APIs are verified without it: backend tests exercise the live document (`/api/v1/openapi.json`, `create_app().openapi()`), and `tests/test_route_security_structural.py` walks the live route table, so new Student routers are checked for authentication, CSRF and permission safeguards automatically.
- At approved integration, Acer regenerates the snapshot from the integrated backend:
  `cd backend; uv run --frozen python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=1, sort_keys=True))" > ../web/tests/contract/openapi.json`
  and records the change with the Student API documentation. No backend-only artifact is introduced.

## 7. Shared files and synchronization

These files receive contributions from both workstreams; keep each contribution in its own delimited block and agree structural changes first: `backend/migrations/env.py`, `backend/app/main.py`, `backend/app/authz/permissions.py`, `backend/tests/test_db_privileges.py`, `backend/tests/test_db_migrations.py`, `backend/tests/test_org_boundaries.py`, `infrastructure/ci-backend-shards.json` (every new test file must be listed once), and `web/tests/contract/openapi.json` (regenerated in the branch that changes the API). Student table grants go in `infrastructure/grants/student.ps1`.

- Student takes approved Main changes with `git merge main` in the Student directory, when the Product Owner authorizes it.
- Student work reaches `main` through a reviewed merge at a checkpoint, with a merge revision if both added migrations, rehearsed on a disposable database first.
- DSM must not be used to synchronise these workstreams, and its scripts still refer to the old paths.
