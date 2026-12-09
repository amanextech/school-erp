# School ERP backend

Local development only. Commands are PowerShell; run `uv` commands from `backend/`.

## First-time setup on a new machine

Skip the first two steps if the volume and secret file already exist; replacing the
password file does not change the password stored in an existing database.

1. `docker volume create school-erp-mariadb-data`
2. Put a long random root password, with no trailing newline, in
   `%LOCALAPPDATA%\SchoolERP\secrets\mariadb-root-password`.
3. From the repository root: `docker compose -f infrastructure/compose.yaml up -d --wait`
4. `.\infrastructure\provision-database.ps1` creates the databases, accounts and the
   `app.env`, `authority.env` and `migrator.env` files in `%LOCALAPPDATA%\SchoolERP`.
5. Migrate `school_erp_dev` and `school_erp_test` (below), then run the provisioning
   script again so the accounts receive their table privileges.

Never run `docker compose down -v` or delete the volume to fix a problem.

## Migrate

`uv` reads backslashes in `--env-file` paths as escapes, so set this once per shell:

```powershell
$secrets = "$env:LOCALAPPDATA\SchoolERP".Replace('\', '/')
```

```powershell
uv run --env-file "$secrets/app.env" --env-file "$secrets/migrator.env" alembic upgrade head
```

That migrates `school_erp_dev`. For `school_erp_test`, set
`$env:SCHOOL_ERP_DB_NAME = "school_erp_test"` first (a value already in the
environment wins over the file) and remove it afterwards.

Revision IDs are sequential: `alembic revision --rev-id 0006 -m "short description"`.

## Database accounts

| Account | May write |
|---|---|
| `school_erp_app` | Organization details, schools, campuses, school–campus links; adds audit and security records |
| `school_erp_authority` | Users, memberships, roles, support grants, organization status, emergency suspensions; adds audit and security records |
| `school_erp_migrator` | Schema, platform operators and the permission catalogue (tooling only) |

Both application accounts have `SELECT`, no `DELETE`, and no way to edit an audit or
security record. Functions marked `@authority_operation` need a session from
`get_authority_session`. A migration that adds a table or column must add it to
`$appWrites` or `$authorityWrites` in `infrastructure/provision-database.ps1`, and the
script must be run again after migrating. The script resets both accounts to exactly
those lists, so do not run it while an application is serving requests.

## Test

Unit tests need no database. Integration tests are opt-in, use only
`school_erp_test` on a loopback host, and are skipped otherwise. Setting
`SCHOOL_ERP_REQUIRE_DB_TESTS=1` turns any skip into a failed run.

```powershell
$env:SCHOOL_ERP_RUN_DB_TESTS = "1"
uv run --env-file "$secrets/app.env" --env-file "$secrets/authority.env" --env-file "$secrets/migrator.env" pytest
```

The privilege tests expect both databases to be migrated and provisioned. Run one test
run at a time: runs share `school_erp_test` and empty its tables.

To prove setup from nothing, without touching your database (CI runs the same script):

```powershell
.\infrastructure\verify-environment.ps1
```

Run it from the repository root, after `uv sync` in `backend/`. It starts a throwaway
MariaDB on port 3317, provisions, migrates, runs every test, backs up, restores,
restarts and removes it. `-RestoreCheck <dump.sql>` also restores your dump there and
migrates the copy, as a rehearsal.

## Organization hierarchy

`app/organizations` holds organizations, schools, campuses and dated school–campus
assignments. Change them through `service` (each call is one committed transaction, on
a session with nothing open) and read them through `repository`. Overlapping
assignment periods are prevented by `service.assign_campus`, not by the database, so do
not insert assignments any other way. There are no HTTP routes yet.

## Access control

- Every service and repository call takes a context naming **who** is asking
  (`app/authz/context.py`). It grants nothing: membership, roles and grants are read
  from the database for each call, so withdrawal applies to the next one.
- Tenant users act through `AuthContext`; roles are organization-wide or per school and
  checked by permission code (`app/authz/permissions.py`), never by role name.
- Platform operators use `PlatformContext` (provisioning only, no tenant data) or
  `SupportContext`, which works only under a customer's grant of at most 7 days.
- Changes to who may do what lock the organization row; other tenant changes lock it
  shared. Keep that order (`app/db/transaction.py`).
- Nothing is authenticated yet: `actor_user_id` has no trustworthy source until
  Milestone 1B, so none of this may be exposed over HTTP before then.

The first Platform Owner is created once per database, by someone holding the
migration credentials. It creates no password. From `backend/`:

```powershell
uv run --env-file "$secrets/app.env" --env-file "$secrets/migrator.env" python -m app.platform.cli bootstrap --email <address>
```

`add-operator`, `set-operator-status`, `grant-role` and `revoke-role` work the same way.

## Audit, delegation and emergency suspension

- Every change records an event in the same transaction; if it cannot be written, the
  change does not happen. Add events with `app/audit/events.py`; never pass client data
  as the actor, organization or subject. Do not put personal values in `changes`.
- Refusals are recorded separately after rollback, rate limited per process
  (`app/audit/denials.py`). Wrap new services and reads in `@guarded`.
- Read history through `app/audit/repository.py` (`audit.view`). Platform operators
  see platform events only.
- Authority that ends cannot create authority that lasts longer. Support grants last
  at most 7 days and are renewed by a new grant, never edited.
- `app/platform/emergency.py` is the only way to stop a customer account. It needs
  `PLATFORM_SECURITY` (`grant-role --role PLATFORM_SECURITY`). It records a
  notification obligation; **nothing is delivered yet**.
- Releasing needs a **second** `PLATFORM_SECURITY` operator (`emergency.review`, outcome
  `RELEASE` or `CONTINUE`), so set up at least two. Review is due in 24 hours;
  `emergency.list_overdue` shows what is late. Lateness releases nothing.
- An organization's only administrator cannot be released. `app/platform/recovery.py`
  records and approves a recovery case, but verifying identity and restoring access
  wait for Milestone 1B.
- A suspended delegator pauses what they delegated. Removed permissions do not come
  back to delegated authority, even if added again.
- Audit retention is a provisional seven-year plan (`app/audit/retention.py`). Nothing
  deletes history.

## Recovery

- Before any structural migration, dump the database to a protected folder outside the
  repository, and check that the file ends with `Dump completed`:

  ```powershell
  docker exec school-erp-mariadb sh -c 'MYSQL_PWD=$(cat $MARIADB_ROOT_PASSWORD_FILE) exec mariadb-dump -uroot --single-transaction --routines --events --result-file=/tmp/backup.sql school_erp_dev'
  New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\SchoolERP\backups" | Out-Null
  docker cp school-erp-mariadb:/tmp/backup.sql "$env:LOCALAPPDATA\SchoolERP\backups\school_erp_dev-$(Get-Date -Format yyyyMMdd-HHmmss).sql"
  docker exec school-erp-mariadb rm /tmp/backup.sql
  ```

- To restore a dump, first into a database you can throw away, then compare it. Table
  privileges are not part of a dump: run the provisioning script after restoring into
  `school_erp_dev`. A restore without errors does not show the file was whole: a dump
  cut between statements also loads. Check for `Dump completed` first.

  ```powershell
  docker cp <dump.sql> school-erp-mariadb:/tmp/restore.sql
  'CREATE DATABASE school_erp_restore' | docker exec -i school-erp-mariadb sh -c 'MYSQL_PWD=$(cat $MARIADB_ROOT_PASSWORD_FILE) exec mariadb -uroot'
  docker exec school-erp-mariadb sh -c 'MYSQL_PWD=$(cat $MARIADB_ROOT_PASSWORD_FILE) exec mariadb -uroot school_erp_restore < /tmp/restore.sql'
  docker exec school-erp-mariadb rm /tmp/restore.sql
  ```

- MariaDB schema changes are not transactional. A failed migration can leave some of
  its changes in place while `alembic current` still shows the previous revision.
  Read the error, compare the actual schema, then fix forward.
- Restore only into a database you have identified as disposable. Never drop a
  database automatically to recover.
- There is no root login over the network. Administer with `docker exec` as above.
  (`compose.yaml` sets `MARIADB_ROOT_HOST` for new volumes. It does not change an
  existing database; recreating the container on the same volume is safe.)
- If the root password no longer matches the secret file, reset it from a temporary
  server on the same volume. Back up the volume first if you can. From the repository
  root, one line at a time:

  ```powershell
  docker stop school-erp-mariadb
  docker run -d --name school-erp-rescue -v school-erp-mariadb-data:/var/lib/mysql -v "$env:LOCALAPPDATA\SchoolERP\secrets:/run/secrets:ro" -v "$PWD\infrastructure:/rescue:ro" mariadb:11.8.10 --skip-grant-tables --skip-networking
  docker exec school-erp-rescue sh /rescue/reset-local-root.sh
  docker stop school-erp-rescue
  docker rm school-erp-rescue
  docker start school-erp-mariadb
  ```
