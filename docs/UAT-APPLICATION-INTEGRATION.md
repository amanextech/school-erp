# UAT Application Integration Guide (UAT-003A)

This document records the container, configuration, and operational requirements for the
application-side UAT prerequisites implemented under `UAT-003A`.

## UAT-AD-001 — Restricted Chrony Socket Integration

The backend supports reading restricted `chronyc -c tracking` CSV output from a mounted Unix
domain socket via `ChronySocketTimeSource` (`backend/app/authz/clock.py`).

### Environment variables

- `SCHOOL_ERP_ENV=staging`
- `SCHOOL_ERP_TIME_SOURCE=chrony` (default in strict environments)
- `SCHOOL_ERP_CHRONY_TRACKING_SOCKET=/run/user/1000/veenakshara-clock-monitor/tracking.sock`
- `SCHOOL_ERP_CHRONY_SOCKET_TIMEOUT=2.0` (optional, seconds, must be positive)
- `SCHOOL_ERP_AUTHZ_CLOCK_WITNESS=<durable-path>` (mandatory durable witness file outside DB/backups)

### Container mount and permissions

Mount only the directory containing the restricted read-only tracking socket into the backend
container (do **not** mount the host `chronyd` control socket or grant `CAP_SYS_TIME`):

```yaml
volumes:
  - /run/user/1000/veenakshara-clock-monitor:/run/user/1000/veenakshara-clock-monitor:ro
```

- Directory permissions: `0750`, owned by the host clock-monitor user.
- **VPS POSIX ACL mapping (R2-04):** container UID `10001` maps to host UID `110000` under Docker
  user-namespace remapping. Grant **only** traverse (`x`) on the directory and read/write (`rw`)
  on `tracking.sock` to host UID `110000` via POSIX ACL (`setfacl`), never world-readable/writable.
  (`SOCK_STREAM` connect on Linux requires write permission on the socket node.)
- Socket permissions: `0660` with POSIX ACL entry for `u:110000:rw` (do not use `0666`/`0777`).
- Do not expose the directory to other containers or users.
- Local read-only verification harness (run on Linux/VPS after deployment, not from Windows):
  `python3 infrastructure/verify-chrony-socket.py --socket /run/user/1000/veenakshara-clock-monitor/tracking.sock --timeout 2.0`
- The backend enforces connection/read timeouts, a 4096-byte payload cap, absolute-path and
  `S_ISSOCK` checks, UTF-8 decoding, and all existing 14-field Chrony tracking validations
  (leap status, reference ID, stratum, reference age, and error bound).

## UAT-AD-002 — Valkey Shared Rate Limiter

The backend provides `ValkeyRateLimiterBackend` (`backend/app/authn/valkey_limiter.py`), loaded
through `SCHOOL_ERP_RATE_LIMITER_FACTORY`:

```env
SCHOOL_ERP_RATE_LIMITER_FACTORY=app.authn.valkey_limiter:create_valkey_rate_limiter_backend
SCHOOL_ERP_VALKEY_HOST=valkey
SCHOOL_ERP_VALKEY_PORT=6379
SCHOOL_ERP_VALKEY_DB=0
SCHOOL_ERP_VALKEY_PASSWORD_FILE=/run/secrets/valkey_password
SCHOOL_ERP_VALKEY_KEY_PREFIX=veenakshara:rl
SCHOOL_ERP_VALKEY_SOCKET_TIMEOUT=1.0
SCHOOL_ERP_VALKEY_CONNECT_TIMEOUT=1.0
```

Alternatively, `SCHOOL_ERP_VALKEY_URL` (e.g. `valkey://...` or `valkeys://...`) may be supplied
from a secret manager or mounted env file.

- Uses the official `valkey` Python client (`valkey==6.2.0`), which sends standard RESP `AUTH`
  commands directly. (Note: `valkey-cli` 8.1.13 requires `REDISCLI_AUTH`, not `VALKEYCLI_AUTH`;
  this CLI nuance does not affect the Python client library.)
- Startup runs `PING` and fails closed with `SecurityConfigurationError` if Valkey is unreachable
  or authentication fails. Staging and production never fall back to in-memory storage.
- Single-bucket `increment()` executes an atomic server-side Lua script that prevents exceeding
  `limit`, sets millisecond TTL (`PEXPIRE`) on creation, and heals keys with `PTTL < 0`.

### Known multi-bucket atomicity limitation — resolved in UAT-003A-R1

`SharedRateLimiter.admit()` now delegates to the backend's optional atomic `admit_all(buckets,
window_seconds=...)` method when available. Both `ValkeyRateLimiterBackend` (single multi-key
Lua script) and `InMemorySharedRateLimiterBackend` (single lock acquisition) check every bucket
limit before incrementing any bucket, so rejected requests never consume quota in other buckets.
The legacy sequential `is_limited()`/`increment()` path remains only as a backward-compatible
fallback for external custom backends implementing the base two-method `SharedRateLimiterBackend`
protocol.

## UAT-AD-003 — Guarded Staging Migrations

`validate_staging_migration_target()` (`backend/app/db/safety.py`) allows migrations only when
**all** of the following are true:

- `SCHOOL_ERP_ENV_CLASS=staging`
- `SCHOOL_ERP_ENV=staging`
- Target database is **not** `school_erp_dev` or `school_erp_test`
- Target user is `school_erp_migrator`
- `SCHOOL_ERP_STAGING_MIGRATION_APPROVED=1`
- `SCHOOL_ERP_STAGING_MIGRATION_TARGET` equals `SCHOOL_ERP_DB_NAME`
- `SCHOOL_ERP_STAGING_MIGRATION_HOST` equals `SCHOOL_ERP_DB_HOST`
- `SCHOOL_ERP_STAGING_BACKUP_VERIFIED=1`
- `SCHOOL_ERP_STAGING_BACKUP_REFERENCE` is non-empty (backup artifact ID / checksum reference)
- `SCHOOL_ERP_STAGING_APPROVAL_MANIFEST` points to a readable, valid, unexpired JSON manifest binding:
  - `environment` (`"staging"`), `database`, `host`, `port`
  - `target_revision` (4-digit revision matching the single Alembic head in `backend/migrations/env.py`)
  - `backup_location` and `backup_sha256` (64-hex digest)
  - `approver`, `approved_at` (ISO-8601 with TZ, not in the future), `expires_at` (ISO-8601 with TZ, `> approved_at` and unexpired)
  - `source_revision` (Git SHA / release identity)
- **Independent backup verification (R2-01):** `backup_location` must exist as a regular,
  non-empty file, stream-hashed with SHA-256 (1 MiB chunks) matching `manifest.backup_sha256`,
  and bound to `settings.database` via either `<backup_location>.meta.json` (recommended: checks
  `database`, `host`, `port`, `target_revision`, `sha256`) or the backup filename.
  `SCHOOL_ERP_STAGING_BACKUP_VERIFIED=1` alone is never treated as proof.
- **Immutable release identity binding (R2-02):** `SCHOOL_ERP_RELEASE_IDENTITY_FILE` must point
  to an immutable, read-only file baked into the container image at CI build time (e.g.,
  `/app/release-identity.json`, owned `root:root` `0444`) containing `source_revision` / `git_sha`
  matching `manifest.source_revision`. Never supply this as a mutable operator env var.
- Alembic graph has a single unambiguous head (`HeadState.SINGLE`, enforced in `backend/migrations/env.py`)

`EnvironmentClass.PRODUCTION` remains refused. The application never runs migrations at startup.

### Empty-database bootstrap note (discovered in UAT-003A-R1)

Revision `0022_school_invitation_permission.py` intentionally stops an unassisted `upgrade head`
from an empty database and requires explicit confirmation flags:

1. `alembic upgrade 0021`
2. `alembic -x school_0022_unapplied=confirmed -x school_admin_targets=none upgrade 0022`
3. `alembic upgrade head` (applies `0022 -> 0047`)

### Assessment of approval manifest independence

The JSON manifest binds all deployment parameters and prevents accidental mismatch or stale
approvals, but a **self-generated local file is not independent authorization**. In deployment:

1. Operator creates and hashes the pre-migration backup (`sha256sum`) and stores it off-database.
2. Product Owner reviews the backup digest, target revision, and release SHA outside the VPS and
   issues explicit approval.
3. Deployment automation writes the approved manifest read-only into the migration step and
   archives it in an external audit log alongside the migration output.
4. For future production environments, add cryptographic signature verification (e.g., Ed25519 /
   Sigstore) over the manifest using a key held outside the VPS.

## UAT-AD-004 — UAT Database Privilege Synchronization

Shared privilege definitions live in `infrastructure/grant-definitions.ps1` (including
`infrastructure/grants/*.ps1`, such as `student.ps1`), reused by both:

- `infrastructure/provision-database.ps1` (local dev/test)
- `infrastructure/sync-uat-privileges.ps1` (single UAT database `school_erp_uat`)

### Required execution sequence

1. **Backup** the target database and record checksum/reference.
2. **Migration rehearsal** against a disposable database with equivalent schema.
3. **Explicit migration approval** (set all required staging guard variables / approval record).
4. **Migration** (`alembic upgrade head` with `school_erp_migrator` only).
5. **Privilege synchronization**:
   - Preview first (read-only): `pwsh infrastructure/sync-uat-privileges.ps1 -Database school_erp_uat -Container <mariadb-container>`
   - Inspect diff and any missing-object warnings.
   - Apply only after review: add `-Apply`.
6. **Independent verification** of schema head, table counts, and least-privilege grants.
