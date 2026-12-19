# School ERP backend

Local development only. Commands are PowerShell; run `uv` commands from `backend/`.

## Status (10 December 2026)

- **Auth and Trust Foundation backend: implemented locally.** Authentication
  (AUTH-001–021: password, email OTP and mobile OTP sign-in and registration, server-side
  sessions, CSRF, rate limiting, fresh reauthentication; no TOTP/MFA, see AUTH-SEC-004) and
  Trust Foundation (TRUST-001–014: standalone-school onboarding, school scopes, support
  grants, approvals infrastructure, verified-email administrator invitation) are exposed
  under `/api/v1` (`auth`, `invitations`, `organizations`). See
  `docs/FOUNDATION-API-REFERENCE.md`.
- **Migrations run through `0020`** (`0020_invitation_platform_inviter`). Persistent
  `school_erp_dev` was upgraded to `0020` in `DB-MIGRATION-001`; legacy `school_erp_test`
  remains at `0019` pending separate retirement. Neither is upgraded automatically.
  See `docs/completed-work/PROJECT-STATUS.md` for current status.
- **Not production-ready.** Qualification is local and disposable (see **Test**); hosted CI
  has not run this code, no production approval types are registered (the approval
  registry is empty), notifications are recorded but never delivered, and no hosting,
  storage or messaging provider is approved. Admissions, Students and Fees are not built.

## Environment variables: runtime versus database target

Two separate variables, which must not be confused:

| Variable | Describes | Values | Read by |
|---|---|---|---|
| `SCHOOL_ERP_ENV` | How the **application** runs | `development` (default when unset), `test`, `staging`, `production` | `app/authn/config.py`. In `staging` and `production` the app refuses to start without strong `SCHOOL_ERP_CSRF_SECRET` and `SCHOOL_ERP_OTP_SECRET` and with `SCHOOL_ERP_COOKIE_SECURE=false`; unset means development with ephemeral secrets and an in-memory rate limiter. |
| `SCHOOL_ERP_ENV_CLASS` | Which **database target** a migration, test or administration command is aimed at | `persistent_local_dev`, `persistent_local_test`, `disposable_verification`, `staging`, `production` | `app/db/safety.py`, `migrations/env.py`, the test harness and `app.platform.cli`. Missing means refuse. |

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

## Workstream sandboxes

Day-to-day development uses `infrastructure/sandbox.ps1`, one isolated database per workstream ([PARALLEL-WORKSTREAMS.md](../docs/PARALLEL-WORKSTREAMS.md)). The sections below about `school-erp-mariadb` describe the authoritative database.

## Migrate

Every database target must declare `SCHOOL_ERP_ENV_CLASS` (`persistent_local_dev`,
`persistent_local_test`, `disposable_verification`, `staging`, or `production`).
`backend/migrations/env.py` fails closed if `SCHOOL_ERP_ENV_CLASS` is missing or if a
persistent database is targeted without explicit approval, target confirmation, and
a verified pre-migration backup.

`uv` reads backslashes in `--env-file` paths as escapes, so set this once per shell:

```powershell
$secrets = "$env:LOCALAPPDATA\SchoolERP".Replace('\', '/')
```

After taking and verifying a backup of `school_erp_dev` (see **Recovery** below),
migrate `school_erp_dev` only with explicit persistent-migration variables:

```powershell
$env:SCHOOL_ERP_ENV_CLASS = "persistent_local_dev"
$env:SCHOOL_ERP_PERSISTENT_MIGRATION_APPROVED = "1"
$env:SCHOOL_ERP_PERSISTENT_MIGRATION_TARGET = "school_erp_dev"
$env:SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED = "1"
uv run --env-file "$secrets/app.env" --env-file "$secrets/migrator.env" alembic upgrade head
```

Clear those variables immediately afterwards.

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

Unit tests need no database (`uv run --frozen pytest`). Integration tests are opt-in
and **refuse to run against persistent databases** (`school-erp-mariadb`, port `3306`,
`school_erp_dev`, or `school_erp_test`). They require a verified disposable environment
provisioned by `infrastructure/verify-environment.ps1` (`SCHOOL_ERP_ENV_CLASS=disposable_verification`,
`SCHOOL_ERP_DISPOSABLE=1`, `SCHOOL_ERP_RUN_DB_TESTS=1`, `SCHOOL_ERP_DISPOSABLE_RUN_ID`,
and `SCHOOL_ERP_DISPOSABLE_IDENTITY_FILE`).

To prove setup from nothing, without touching your persistent database (CI runs the same script):

```powershell
.\infrastructure\verify-environment.ps1
```

Run it from the repository root, after `uv sync` in `backend/`. It starts a throwaway
MariaDB (`school-erp-verify-<runid>-db`) on port `3317` with unique databases
(`school_erp_v_<runid>_dev` and `school_erp_v_<runid>_test`), provisions, migrates,
runs every test (failing on any skip), backs up, restores, restarts, verifies damaged-backup
rejection, and removes the container, volume, and temporary identity files.
`-RestoreCheck <dump.sql>` also restores your dump there and migrates the copy, as a rehearsal.

## Development-machine migration readiness

When moving School ERP to another development machine:
1. **Persistent databases** (`school_erp_dev` on `school-erp-mariadb:3306`) are never
   targeted by `pytest` or `verify-environment.ps1`.
2. **Disposable verification** uses `.\infrastructure\verify-environment.ps1` (non-3306 port,
   `disposable-env.json` run identity, and unique `school_erp_v_<runid>_*` databases).
3. **Backup before persistent migration:** always dump `school_erp_dev`, verify the
   trailing `Dump completed` marker, and rehearse with `-RestoreCheck <dump.sql>` before
   setting the persistent migration approval variables.

## Organization hierarchy

`app/organizations` holds organizations, schools, campuses and dated school–campus
assignments. Change them through `service` (each call is one committed transaction, on
a session with nothing open) and read them through `repository`. Overlapping
assignment periods are prevented by `service.assign_campus`, not by the database, so do
not insert assignments any other way. HTTP access is through `app/api/organizations.py`.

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
- Over HTTP, `actor_user_id` comes only from the authenticated server-side session
  (`app/api/dependencies.py`), never from the request body. Code that is not reached
  through an authenticated route must still be given a context by trusted server code.

The first Platform Owner is created once per database, by someone holding the
migration credentials. It creates no password.

**Current limitation:** `app.platform.cli` checks its target with the same guard as
schema migrations (`validate_migration_target`). It therefore refuses to run unless
`SCHOOL_ERP_ENV_CLASS` is set, and for a persistent database it also needs the three
persistent-migration approval variables shown under **Migrate**, including a verified
backup, even though the command changes data rather than schema. Use them exactly as
for a migration, take and verify the backup first, and clear them afterwards. Do not
work around the guard. From `backend/`:

```powershell
$env:SCHOOL_ERP_ENV_CLASS = "persistent_local_dev"
$env:SCHOOL_ERP_PERSISTENT_MIGRATION_APPROVED = "1"
$env:SCHOOL_ERP_PERSISTENT_MIGRATION_TARGET = "school_erp_dev"
$env:SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED = "1"
uv run --env-file "$secrets/app.env" --env-file "$secrets/migrator.env" python -m app.platform.cli bootstrap --email <address>
```

`add-operator`, `set-operator-status`, `grant-role` and `revoke-role` work the same way.
Deactivating an operator or revoking a role also ends that operator's sessions.

**Owner sign-in credential (OWNER-ACTIVATION-001).** `bootstrap` creates no password.
Give the bootstrapped owner one, once, with the same guard variables:

```powershell
uv run --env-file "$secrets/app.env" --env-file "$secrets/migrator.env" python -m app.platform.cli activate-owner --user-id <id> --username <username>
```

The password is typed twice at a hidden prompt (never on the command line). For
automation only, `--password-stdin` reads one line from stdin. The command does not
verify the email: platform authority starts when the owner verifies that email in the
app (`/account/contacts`); until then `/auth/me` reports `platform_activation_pending`
and platform actions are refused with `PLATFORM_ACTIVATION_PENDING`.

**Other operators' sign-in credential (PLATFORM-ACCOUNT-001).** An operator added with
`add-operator` (any active role, e.g. `PLATFORM_LEGAL_EDITOR`) gets its one-time
credential the same way with `activate-operator --user-id <id> --username <username>`.
It grants no role, never replaces an existing credential and never verifies the email;
the verified-email gate applies exactly as for the owner.

**Capture-only email/SMS (development and test only).** `SCHOOL_ERP_DELIVERY_CAPTURE=memory`
or `file` records OTPs and recovery links instead of sending them (`file` also needs
`SCHOOL_ERP_DELIVERY_CAPTURE_DIR` and `SCHOOL_ERP_DELIVERY_CAPTURE_RUN_ID`). Unset means
off. Any `SCHOOL_ERP_ENV` other than `development`/`test` refuses to start with it set.
`infrastructure/e2e-environment.ps1` uses it for browser acceptance.

**Follow-up (not done):** give administration commands their own target guard,
separate from schema-migration approval, so that granting a role does not require
migration approval. This needs a separate authorized change; the guard is unchanged.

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
  records and approves a recovery case. Verifying identity and restoring access are
  **not implemented**: the database accepts only `NOT_VERIFIED` identity and no
  executed state, so an only administrator still cannot be restored through the
  application.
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
