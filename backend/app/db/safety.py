"""Fail-closed database target validation for tests, migrations, and drills (INC-001).

All database-dependent tests and disposable migrations must prove their target is
disposable through multiple independent checks. Persistent targets (port 3306,
container ``school-erp-mariadb``, or ``school_erp_dev`` / ``school_erp_test``) are
refused by automated test harnesses.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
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


def validate_migration_target(
    settings: DatabaseSettings,
    *,
    env: Mapping[str, str] | None = None,
) -> None:
    """Fail-closed migration target guard shared by Alembic env.py."""
    env = os.environ if env is None else env
    try:
        env_class = environment_class(env)
    except DatabaseConfigError as error:
        raise UnsafeTargetError(f"Refusing to migrate: {error}") from error

    if env_class is EnvironmentClass.DISPOSABLE_VERIFICATION:
        validate_disposable_target(settings, expected_role="migration", env=env)
        return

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
        return

    raise UnsafeTargetError(
        f"Refusing to migrate environment class {env_class.value!r}: deployment migrations are not enabled."
    )
