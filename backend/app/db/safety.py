"""Fail-closed database target validation for tests, migrations, and drills (INC-001).

All database-dependent tests and disposable migrations must prove their target is
disposable through multiple independent checks. Persistent targets (port 3306,
container ``school-erp-mariadb``, or ``school_erp_dev`` / ``school_erp_test``) are
refused by automated test harnesses.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.db.config import (
    DatabaseConfigError,
    DatabaseSettings,
    EnvironmentClass,
    environment_class,
)

PERSISTENT_CONTAINER = "school-erp-mariadb"
PERSISTENT_PORT = 3306
PERSISTENT_DATABASES = frozenset({"school_erp_dev", "school_erp_test"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DISPOSABLE_CONTAINER_PREFIX = "school-erp-verify-"


class UnsafeTargetError(RuntimeError):
    """Raised when a test, migration, or drill attempts to touch an unverified or persistent DB."""


@dataclass(frozen=True, slots=True)
class DisposableIdentity:
    """Provisioned metadata for a single disposable verification run."""

    run_id: str
    env_class: str
    container: str
    volume: str
    host: str
    port: int
    dev_database: str
    test_database: str


def load_disposable_identity(env: Mapping[str, str] | None = None) -> DisposableIdentity:
    """Load and validate the provisioned disposable identity JSON file."""
    env = os.environ if env is None else env
    raw_path = env.get("SCHOOL_ERP_DISPOSABLE_IDENTITY_FILE", "").strip()
    if not raw_path:
        raise UnsafeTargetError(
            "Refusing database operation: SCHOOL_ERP_DISPOSABLE_IDENTITY_FILE is not set."
        )
    path = Path(raw_path)
    if not path.is_file():
        raise UnsafeTargetError(
            f"Refusing database operation: disposable identity file does not exist ({raw_path})."
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise UnsafeTargetError(
            f"Refusing database operation: unreadable disposable identity file ({raw_path})."
        ) from error
    if not isinstance(payload, dict):
        raise UnsafeTargetError("Refusing database operation: invalid disposable identity format.")

    required = ("run_id", "env_class", "container", "volume", "host", "port", "dev_database", "test_database")
    missing = [key for key in required if key not in payload or payload[key] in ("", None)]
    if missing:
        raise UnsafeTargetError(
            f"Refusing database operation: disposable identity missing {', '.join(missing)}."
        )
    if not isinstance(payload["port"], int) or not 0 < payload["port"] < 65536:
        raise UnsafeTargetError("Refusing database operation: invalid port in disposable identity.")
    if payload["env_class"] != EnvironmentClass.DISPOSABLE_VERIFICATION.value:
        raise UnsafeTargetError(
            "Refusing database operation: disposable identity env_class is not disposable_verification."
        )
    return DisposableIdentity(
        run_id=str(payload["run_id"]),
        env_class=str(payload["env_class"]),
        container=str(payload["container"]),
        volume=str(payload["volume"]),
        host=str(payload["host"]),
        port=int(payload["port"]),
        dev_database=str(payload["dev_database"]),
        test_database=str(payload["test_database"]),
    )


def validate_disposable_target(
    settings: DatabaseSettings,
    *,
    expected_role: str = "test",
    env: Mapping[str, str] | None = None,
) -> DisposableIdentity:
    """Verify via multiple independent checks that ``settings`` targets a disposable DB."""
    env = os.environ if env is None else env
    try:
        env_class = environment_class(env)
    except DatabaseConfigError as error:
        raise UnsafeTargetError(f"Refusing database operation: {error}") from error
    if env_class is not EnvironmentClass.DISPOSABLE_VERIFICATION:
        raise UnsafeTargetError(
            f"Refusing database operation: SCHOOL_ERP_ENV_CLASS={env_class.value!r} is not disposable_verification."
        )
    if env.get("SCHOOL_ERP_DISPOSABLE") != "1":
        raise UnsafeTargetError(
            "Refusing database operation: SCHOOL_ERP_DISPOSABLE=1 authorization is missing."
        )
    if expected_role == "test" and env.get("SCHOOL_ERP_RUN_DB_TESTS") != "1":
        raise UnsafeTargetError(
            "Refusing test database operation: SCHOOL_ERP_RUN_DB_TESTS=1 is not set."
        )
    if settings.host not in LOOPBACK_HOSTS:
        raise UnsafeTargetError(
            f"Refusing database operation: host {settings.host!r} is not a loopback address."
        )
    if settings.port == PERSISTENT_PORT:
        raise UnsafeTargetError(
            f"Refusing database operation: port {PERSISTENT_PORT} belongs to persistent MariaDB."
        )
    if settings.database in PERSISTENT_DATABASES:
        raise UnsafeTargetError(
            f"Refusing database operation: {settings.database!r} is a persistent database name."
        )

    container = env.get("SCHOOL_ERP_CONTAINER", "").strip()
    if not container or container == PERSISTENT_CONTAINER or not container.startswith(DISPOSABLE_CONTAINER_PREFIX):
        raise UnsafeTargetError(
            f"Refusing database operation: container {container!r} is not a verified disposable container."
        )
    run_id = env.get("SCHOOL_ERP_DISPOSABLE_RUN_ID", "").strip()
    if not run_id:
        raise UnsafeTargetError(
            "Refusing database operation: SCHOOL_ERP_DISPOSABLE_RUN_ID is not set."
        )

    identity = load_disposable_identity(env)
    if identity.run_id != run_id:
        raise UnsafeTargetError(
            f"Refusing database operation: run_id mismatch ({run_id!r} != {identity.run_id!r})."
        )
    if identity.container != container:
        raise UnsafeTargetError(
            f"Refusing database operation: container mismatch ({container!r} != {identity.container!r})."
        )
    if identity.host != settings.host or identity.port != settings.port:
        raise UnsafeTargetError(
            "Refusing database operation: connection host/port does not match disposable identity."
        )
    if (
        identity.dev_database in PERSISTENT_DATABASES
        or identity.test_database in PERSISTENT_DATABASES
        or identity.dev_database == identity.test_database
    ):
        raise UnsafeTargetError(
            "Refusing database operation: disposable identity names persistent or duplicate databases."
        )

    if expected_role == "test" and settings.database != identity.test_database:
        raise UnsafeTargetError(
            f"Refusing test operation: database {settings.database!r} != disposable test database {identity.test_database!r}."
        )
    if expected_role == "migration" and settings.database not in {
        identity.dev_database,
        identity.test_database,
    }:
        raise UnsafeTargetError(
            f"Refusing to migrate unexpected database {settings.database!r}."
        )
    if expected_role == "seed" and settings.database != identity.dev_database:
        raise UnsafeTargetError(
            f"Refusing seed drill: database {settings.database!r} != disposable dev database {identity.dev_database!r}."
        )
    return identity


def validate_settings_consistency(*all_settings: DatabaseSettings) -> None:
    """Ensure app, authority, and migrator settings target the exact same host, port, and database."""
    if not all_settings:
        return
    first = (all_settings[0].host, all_settings[0].port, all_settings[0].database)
    for other in all_settings[1:]:
        target = (other.host, other.port, other.database)
        if target != first:
            raise UnsafeTargetError(
                f"Refusing database operation: mismatched connection targets {first!r} vs {target!r}."
            )


_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_REVISION_RE = re.compile(r"^\d{4}$")


@dataclass(frozen=True, slots=True)
class StagingMigrationApproval:
    """Auditable staging/UAT migration approval manifest (UAT-003A-R1)."""

    environment: str
    database: str
    host: str
    port: int
    target_revision: str
    backup_location: str
    backup_sha256: str
    approver: str
    approved_at: datetime
    expires_at: datetime
    source_revision: str


def _parse_utc_timestamp(raw: object, field_name: str) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: manifest field {field_name!r} must be an ISO-8601 timestamp."
        )
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: invalid ISO-8601 timestamp for {field_name!r}."
        ) from error
    if parsed.tzinfo is None:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: manifest field {field_name!r} must include a timezone offset."
        )
    return parsed.astimezone(UTC)


def load_staging_migration_manifest(
    env: Mapping[str, str] | None = None,
    *,
    now: datetime | None = None,
) -> StagingMigrationApproval:
    """Load and validate the staging migration approval manifest JSON file."""
    env = os.environ if env is None else env
    raw_path = env.get("SCHOOL_ERP_STAGING_APPROVAL_MANIFEST", "").strip()
    if not raw_path:
        raise UnsafeTargetError(
            "Refusing to migrate staging target: SCHOOL_ERP_STAGING_APPROVAL_MANIFEST is not set."
        )
    path = Path(raw_path)
    if not path.is_file():
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: approval manifest file does not exist ({raw_path})."
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: unreadable or malformed approval manifest ({raw_path})."
        ) from error
    if not isinstance(payload, dict):
        raise UnsafeTargetError(
            "Refusing to migrate staging target: approval manifest must be a JSON object."
        )

    required = (
        "environment",
        "database",
        "host",
        "port",
        "target_revision",
        "backup_location",
        "backup_sha256",
        "approver",
        "approved_at",
        "expires_at",
        "source_revision",
    )
    missing = [key for key in required if key not in payload or payload[key] in ("", None)]
    if missing:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: approval manifest missing {', '.join(missing)}."
        )

    if not isinstance(payload["port"], int) or isinstance(payload["port"], bool) or not 0 < payload["port"] < 65536:
        raise UnsafeTargetError(
            "Refusing to migrate staging target: approval manifest port must be an integer between 1 and 65535."
        )
    backup_sha256 = str(payload["backup_sha256"]).strip()
    if not _SHA256_RE.fullmatch(backup_sha256):
        raise UnsafeTargetError(
            "Refusing to migrate staging target: approval manifest backup_sha256 must be a 64-character hex digest."
        )
    target_revision = str(payload["target_revision"]).strip()
    if not _REVISION_RE.fullmatch(target_revision):
        raise UnsafeTargetError(
            "Refusing to migrate staging target: approval manifest target_revision must be a 4-digit revision ID."
        )

    approved_at = _parse_utc_timestamp(payload["approved_at"], "approved_at")
    expires_at = _parse_utc_timestamp(payload["expires_at"], "expires_at")
    current_time = (now or datetime.now(UTC)).astimezone(UTC)
    if expires_at <= approved_at:
        raise UnsafeTargetError(
            "Refusing to migrate staging target: approval manifest expires_at must be after approved_at."
        )
    if approved_at > current_time:
        raise UnsafeTargetError(
            "Refusing to migrate staging target: approval manifest approved_at is in the future."
        )
    if expires_at <= current_time:
        raise UnsafeTargetError(
            "Refusing to migrate staging target: approval manifest has expired."
        )

    return StagingMigrationApproval(
        environment=str(payload["environment"]).strip().lower(),
        database=str(payload["database"]).strip(),
        host=str(payload["host"]).strip(),
        port=int(payload["port"]),
        target_revision=target_revision,
        backup_location=str(payload["backup_location"]).strip(),
        backup_sha256=backup_sha256.lower(),
        approver=str(payload["approver"]).strip(),
        approved_at=approved_at,
        expires_at=expires_at,
        source_revision=str(payload["source_revision"]).strip(),
    )


_BACKUP_CHUNK_BYTES = 1024 * 1024  # 1 MiB bounded streaming read


def verify_staging_backup_artifact(
    manifest: StagingMigrationApproval,
    settings: DatabaseSettings,
    *,
    chunk_size: int = _BACKUP_CHUNK_BYTES,
) -> str:
    """Independently verify backup existence, non-empty size, DB binding, and streaming SHA-256 (R2-01)."""
    if chunk_size <= 0:
        raise UnsafeTargetError("Refusing to verify backup: chunk_size must be positive.")
    path = Path(manifest.backup_location)
    if not path.is_file():
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: backup artifact does not exist ({manifest.backup_location})."
        )
    try:
        size = path.stat().st_size
    except OSError as error:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: backup artifact is unreadable ({type(error).__name__})."
        ) from error
    if size <= 0:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: backup artifact is empty ({manifest.backup_location})."
        )

    # Check backup-to-database binding via optional metadata sidecar or filename.
    sidecar = Path(f"{manifest.backup_location}.meta.json")
    if sidecar.is_file():
        try:
            meta = json.loads(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise UnsafeTargetError(
                "Refusing to migrate staging target: backup metadata sidecar is unreadable or malformed."
            ) from error
        if not isinstance(meta, dict):
            raise UnsafeTargetError(
                "Refusing to migrate staging target: backup metadata sidecar must be a JSON object."
            )
        meta_db = str(meta.get("database", "")).strip()
        if meta_db != settings.database:
            raise UnsafeTargetError(
                f"Refusing to migrate staging target: backup metadata database mismatch ({meta_db!r} != {settings.database!r})."
            )
        if "host" in meta and str(meta["host"]).strip() != settings.host:
            raise UnsafeTargetError(
                f"Refusing to migrate staging target: backup metadata host mismatch ({meta['host']!r} != {settings.host!r})."
            )
        if "port" in meta and meta["port"] != settings.port:
            raise UnsafeTargetError(
                f"Refusing to migrate staging target: backup metadata port mismatch ({meta['port']!r} != {settings.port!r})."
            )
        if "target_revision" in meta and str(meta["target_revision"]).strip() != manifest.target_revision:
            raise UnsafeTargetError(
                "Refusing to migrate staging target: backup metadata target_revision mismatch."
            )
        if "sha256" in meta:
            meta_sha = str(meta["sha256"]).strip().lower()
            if not hmac.compare_digest(meta_sha, manifest.backup_sha256):
                raise UnsafeTargetError(
                    "Refusing to migrate staging target: backup metadata sha256 does not match approval manifest."
                )
    elif settings.database not in path.name:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: backup filename {path.name!r} does not reference "
            f"database {settings.database!r} and no metadata sidecar (.meta.json) is present."
        )

    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError as error:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: failed reading backup artifact ({type(error).__name__})."
        ) from error

    actual_sha = digest.hexdigest().lower()
    if not hmac.compare_digest(actual_sha, manifest.backup_sha256):
        raise UnsafeTargetError(
            "Refusing to migrate staging target: backup artifact SHA-256 digest does not match approval manifest."
        )
    return actual_sha


def verify_release_identity(
    manifest: StagingMigrationApproval,
    *,
    env: Mapping[str, str] | None = None,
) -> str:
    """Verify manifest source_revision against immutable deployment identity file (R2-02)."""
    env = os.environ if env is None else env
    raw_path = env.get("SCHOOL_ERP_RELEASE_IDENTITY_FILE", "").strip()
    if not raw_path:
        raise UnsafeTargetError(
            "Refusing to migrate staging target: SCHOOL_ERP_RELEASE_IDENTITY_FILE is not set."
        )
    path = Path(raw_path)
    if not path.is_file():
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: release identity file does not exist ({raw_path})."
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: unreadable or malformed release identity file ({raw_path})."
        ) from error
    if not isinstance(payload, dict):
        raise UnsafeTargetError(
            "Refusing to migrate staging target: release identity file must be a JSON object."
        )
    actual_revision = str(
        payload.get("source_revision") or payload.get("git_sha") or payload.get("release_revision") or ""
    ).strip()
    if not actual_revision:
        raise UnsafeTargetError(
            "Refusing to migrate staging target: release identity file missing source_revision."
        )
    if not hmac.compare_digest(actual_revision, manifest.source_revision):
        raise UnsafeTargetError(
            "Refusing to migrate staging target: approval manifest source_revision does not match "
            f"deployed release identity ({manifest.source_revision!r} != {actual_revision!r})."
        )
    return actual_revision


def validate_staging_migration_target(
    settings: DatabaseSettings,
    *,
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> StagingMigrationApproval:
    """Fail-closed migration approval guard for dedicated staging/UAT databases (UAT-AD-003, R1-02).

    Requires explicit agreement between ``SCHOOL_ERP_ENV`` and ``SCHOOL_ERP_ENV_CLASS``,
    explicit migration approval, exact database and host match against configured target
    variables, non-persistent database name, verified pre-migration backup evidence, and
    a valid, unexpired ``SCHOOL_ERP_STAGING_APPROVAL_MANIFEST`` binding all parameters.
    """
    env = os.environ if env is None else env
    app_env = env.get("SCHOOL_ERP_ENV", "").strip().lower()
    if app_env != EnvironmentClass.STAGING.value:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: SCHOOL_ERP_ENV={app_env!r} must be 'staging'."
        )
    if settings.database in PERSISTENT_DATABASES:
        raise UnsafeTargetError(
            f"Refusing to migrate staging target: {settings.database!r} is a persistent local database."
        )
    if settings.user != "school_erp_migrator":
        raise UnsafeTargetError(
            f"Refusing to migrate staging target with unexpected user {settings.user!r}; "
            "expected 'school_erp_migrator'."
        )

    approved = env.get("SCHOOL_ERP_STAGING_MIGRATION_APPROVED") == "1"
    target = env.get("SCHOOL_ERP_STAGING_MIGRATION_TARGET", "").strip()
    expected_host = env.get("SCHOOL_ERP_STAGING_MIGRATION_HOST", "").strip()
    backup_verified = env.get("SCHOOL_ERP_STAGING_BACKUP_VERIFIED") == "1"
    backup_ref = env.get("SCHOOL_ERP_STAGING_BACKUP_REFERENCE", "").strip()

    missing_or_invalid: list[str] = []
    if not approved:
        missing_or_invalid.append("SCHOOL_ERP_STAGING_MIGRATION_APPROVED=1")
    if not target:
        missing_or_invalid.append("SCHOOL_ERP_STAGING_MIGRATION_TARGET")
    elif target != settings.database:
        missing_or_invalid.append(
            f"target mismatch ({target!r} != {settings.database!r})"
        )
    if not expected_host:
        missing_or_invalid.append("SCHOOL_ERP_STAGING_MIGRATION_HOST")
    elif expected_host != settings.host:
        missing_or_invalid.append(
            f"host mismatch ({expected_host!r} != {settings.host!r})"
        )
    if not backup_verified:
        missing_or_invalid.append("SCHOOL_ERP_STAGING_BACKUP_VERIFIED=1")
    if not backup_ref:
        missing_or_invalid.append("SCHOOL_ERP_STAGING_BACKUP_REFERENCE")

    if missing_or_invalid:
        raise UnsafeTargetError(
            f"Refusing to migrate staging database {settings.database!r}: "
            + ", ".join(missing_or_invalid)
            + "."
        )

    manifest = load_staging_migration_manifest(env, now=now)
    mismatches: list[str] = []
    if manifest.environment != EnvironmentClass.STAGING.value:
        mismatches.append(f"environment ({manifest.environment!r} != 'staging')")
    if manifest.database != settings.database:
        mismatches.append(f"database ({manifest.database!r} != {settings.database!r})")
    if manifest.host != settings.host:
        mismatches.append(f"host ({manifest.host!r} != {settings.host!r})")
    if manifest.port != settings.port:
        mismatches.append(f"port ({manifest.port!r} != {settings.port!r})")
    if not manifest.approver or not manifest.backup_location or not manifest.source_revision:
        mismatches.append("blank approver, backup_location, or source_revision")
    if mismatches:
        raise UnsafeTargetError(
            "Refusing to migrate staging database: approval manifest mismatch: "
            + ", ".join(mismatches)
            + "."
        )
    verify_staging_backup_artifact(manifest, settings)
    verify_release_identity(manifest, env=env)
    return manifest


def validate_migration_target(
    settings: DatabaseSettings,
    *,
    env: Mapping[str, str] | None = None,
) -> StagingMigrationApproval | None:
    """Fail-closed migration target guard shared by Alembic env.py."""
    env = os.environ if env is None else env
    try:
        env_class = environment_class(env)
    except DatabaseConfigError as error:
        raise UnsafeTargetError(f"Refusing to migrate: {error}") from error

    if env_class is EnvironmentClass.DISPOSABLE_VERIFICATION:
        validate_disposable_target(settings, expected_role="migration", env=env)
        return None

    if env_class in (
        EnvironmentClass.PERSISTENT_LOCAL_DEV,
        EnvironmentClass.PERSISTENT_LOCAL_TEST,
    ):
        if settings.database not in PERSISTENT_DATABASES:
            raise UnsafeTargetError(
                f"Refusing to migrate unexpected database {settings.database!r}."
            )
        approved = env.get("SCHOOL_ERP_PERSISTENT_MIGRATION_APPROVED") == "1"
        target_match = env.get("SCHOOL_ERP_PERSISTENT_MIGRATION_TARGET") == settings.database
        backup_verified = env.get("SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED") == "1"
        if not (approved and target_match and backup_verified):
            raise UnsafeTargetError(
                f"Refusing to migrate persistent database {settings.database!r} without explicit "
                "persistent migration approval, target confirmation, and verified backup."
            )
        return None

    if env_class is EnvironmentClass.STAGING:
        return validate_staging_migration_target(settings, env=env)

    raise UnsafeTargetError(
        f"Refusing to migrate environment class {env_class.value!r}: deployment migrations are not enabled."
    )
