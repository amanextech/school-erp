# Parallel Workstreams — Acer and ASUS (PAR-003)

**Status:** operating procedure established by `PAR-003` (17 December 2026) under the Product Owner's Controlled Development Autonomy. Scope: database and backend only. Product decisions in this file are those recorded in the PAR-003 assignment; nothing here is a new product decision.

## 1. Model

| | Acer (primary integration authority) | ASUS (Student Foundation) |
|---|---|---|
| Work | School Foundation, shared work, **all of `web/`** | Student Foundation database and backend (STU-001–STU-029) |
| Git | `main` and Acer's branches | `feature/student-foundation`, worktree `D:\School-ERP-Student` |
| Migration identifiers | `0036`, `0037`, … ascending | `0999`, `0998`, … descending |
| Persistent database | Acer's own `school_erp_dev` | ASUS's own `school_erp_dev` |

Common origin: Git `397de05`, Alembic `0035`. The two persistent databases are independent local instances.

## 2. Exchange mechanisms

- **Source code:** Git only (feature branch → GitHub → Acer-led integration). Nothing merges to `main` from ASUS.
- **Databases:** never copied between machines during parallel development. Schema changes travel as Alembic revisions in Git and are applied to each machine's database by the controlled procedure (disposable rehearsal first; persistent activation per accepted batch with Product Owner approval, `MIG-01`–`MIG-05`).
- **Development Session Manager (DSM) 1.0.3 must not be used to synchronise diverged sessions.** It transfers one development lineage (code, database, environment) from one machine to another; a `PULL`/`PUSH`/full-session restore would overwrite the receiving machine's active workstream and database. DSM was used once for the baseline transfer and is not repeated. DSM compatibility with merged histories is a separate, later work item; DSM scripts were not modified by PAR-003.

## 3. Migration numbering and graph rules

Alembic runs migrations by `down_revision` links, never by number. Numbers only identify the owner:

- `0001`–`0035`: historical, activated, never edited. Tests that mean a historical revision name it explicitly (for example `upgrade "0035"`).
- `0036`–`0899`: Acer. `0900`–`0999`: ASUS. Chain: `0999` ← `0035`, `0998` ← `0999`, `0997` ← `0998`, …
- A workstream revision may depend only on the baseline or its own history. A Student revision depending on an Acer revision (or the reverse) before integration is an **invalid graph**.

`backend/app/db/migration_graph.py` classifies the graph (read-only):

| State | Meaning | Tooling behaviour |
|---|---|---|
| `single` | one head (normal on either branch, and after integration) | `upgrade head` works; tests use the graph's head |
| `parallel` | exactly one head per workstream, both descending from `0035` — legitimate only on an integration branch before the merge revision | `upgrade head` is refused by Alembic and by `single_head()` (ambiguous target); name revisions explicitly or `upgrade heads` on a **disposable** database only |
| `invalid` | two heads in one workstream, a head not descending from `0035`, an identifier outside both ranges, a cross-workstream dependency | refused everywhere |

**Persistent databases:** `migrations/env.py` refuses to migrate a persistent database from a graph that is not `single`, even if `heads` is named explicitly and all persistent-approval variables are set. Parallel heads are never applied to a persistent database until a reviewed merge revision exists. `upgrade head` was **not** globally changed to `upgrade heads`.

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

## 7. Shared-file registry (integration expectations)

PAR-003 added **no** Student tables, models, permissions or endpoints. These files are shared and will each receive one Student contribution; each contribution is a separate, clearly delimited block to keep integration conflicts trivial:

| Shared file | Student contribution | Note |
|---|---|---|
| `backend/migrations/env.py` | one `from app.students... import models` line per module, in its own comment block after the existing imports | Acer also appends imports |
| `backend/app/main.py` | `include_router` lines in a separate block after the existing ones | Acer also appends |
| `backend/app/authz/permissions.py` (`CATALOGUE`) | Student permission codes in one delimited block | each also needs a seeding migration; `test_fresh_schema_install_then_repeat` compares `len(ALL)` with the seeded count |
| `backend/tests/test_db_privileges.py` | expectations for Student tables | |
| `backend/tests/test_db_migrations.py` | `EVERYTHING` set (table names) | grows per migration on both workstreams → textual conflict at integration is expected and trivial |
| `backend/tests/test_org_boundaries.py` | tenancy/boundary assertions for new tables | |
| `docs/completed-work/PROJECT-STATUS.md`, `MILESTONE-REGISTER.md`, `docs/FOUNDATION-API-REFERENCE.md` | milestone records | not updated by PAR-003 to avoid cross-workstream edits; reconciled at integration |

## 8. Future integration (not performed)

1. Review both migration histories, shared schema, seed data and shared application code.
2. Resolve conflicts; add one reviewed Alembic **merge revision** (`down_revision = (<acer head>, <asus head>)`).
3. Rehearse on disposable databases from both branch tips (Acer-tip → merged, ASUS-tip → merged); a syntactically valid merge does not prove semantic schema compatibility.
4. Validate backups, regenerate the OpenAPI snapshot (§6), re-run provisioning grants.
5. Product Owner approval before any persistent activation.

Known items for that policy: any Student test that asserts the exact table set or permission count will need reconciliation with Acer's additions; DSM needs a merged-history design before reuse.

## 9. Student Foundation contribution (STU-IMPL-001)

The shared-file contributions listed in §7 now exist for the first Student batch (migrations `0999`–`0997`, ten permissions, eight tables). Details and the full changed-file table are in [`STUDENT-FOUNDATION-001.md`](STUDENT-FOUNDATION-001.md). Nothing is activated persistently.

## 10. Student lifecycle contribution (STU-IMPL-006)

Candidate migration `0991` (eight tables, `TRANSFER` record origin, fourteen permissions, one router) extends the §7 shared files in the same delimited-block style. Details: [`STUDENT-FOUNDATION-001.md`](STUDENT-FOUNDATION-001.md). It is unactivated; it must precede any merge revision design that includes the Student chain.

## 11. Student governance contribution (STU-IMPL-007)

Candidate migration `0990` (ten tables, `IMPORT` record origin, fifteen permissions, one router, contact masking in the existing related-person responses) extends the §7 shared files in the same delimited-block style. Details: [`STUDENT-FOUNDATION-001.md`](STUDENT-FOUNDATION-001.md). It is unactivated and revises `0991`; Acer must regenerate `web/tests/contract/openapi.json` (35 new routes, multipart upload, masked contact fields).

## 12. After integration (INT-07; takes effect when the integrated baseline is accepted)

| Owner | School Foundation activities |
|---|---|
| Acer | `SCH-025`, `SCH-026`, `SCH-027`, `SCH-031`, `SCH-032`, `SCH-034`, `SCH-035` |
| ASUS | `SCH-014`, `SCH-015`, `SCH-020`, `SCH-021`, `SCH-022`, `SCH-028`, `SCH-029`, `SCH-030` |
| Shared, last | `SCH-033` |

- Both workstreams start from the accepted integrated head (`0042`). Acer keeps ascending identifiers
  (`0043`, …) and ASUS descending ones (`0988`, …). Two revisions built on the same head need a reviewed merge
  revision before either reaches a persistent database.
- Both Claude accounts work on the Acer machine (Product Owner, 18 December 2026); "Acer" and "ASUS" above name
  workstreams, not machines, and the integrated environment is not synchronized to ASUS.
- Shared files (§7) are still coordinated; no new Frontend activity starts before acceptance.
