"""Negative safety tests for database target guards and concurrency classification (INC-001, RISK-002)."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy.exc import OperationalError

from app.db.config import DatabaseConfigError, DatabaseSettings, EnvironmentClass, environment_class
from app.db.safety import (
    UnsafeTargetError,
    validate_disposable_target,
    validate_migration_target,
    validate_settings_consistency,
)
from app.db.transaction import RETRYABLE, service_transaction
from app.errors import ConcurrentUpdate


def _valid_disposable_setup(tmp_path: Path) -> tuple[DatabaseSettings, dict[str, str]]:
    identity_file = tmp_path / "disposable-env.json"
    identity_file.write_text(
        json.dumps(
            {
                "run_id": "abc12345",
                "env_class": EnvironmentClass.DISPOSABLE_VERIFICATION.value,
                "container": "school-erp-verify-abc12345-db",
                "volume": "school-erp-verify-abc12345-data",
                "host": "127.0.0.1",
                "port": 3317,
                "dev_database": "school_erp_v_abc12345_dev",
                "test_database": "school_erp_v_abc12345_test",
            }
        ),
        encoding="utf-8",
    )
    settings = DatabaseSettings(
        host="127.0.0.1",
        port=3317,
        database="school_erp_v_abc12345_test",
        user="school_erp_app",
        password="synthetic-test-password",
    )
    env = {
        "SCHOOL_ERP_ENV_CLASS": EnvironmentClass.DISPOSABLE_VERIFICATION.value,
        "SCHOOL_ERP_DISPOSABLE": "1",
        "SCHOOL_ERP_RUN_DB_TESTS": "1",
        "SCHOOL_ERP_CONTAINER": "school-erp-verify-abc12345-db",
        "SCHOOL_ERP_DISPOSABLE_RUN_ID": "abc12345",
        "SCHOOL_ERP_DISPOSABLE_IDENTITY_FILE": str(identity_file),
    }
    return settings, env


def test_valid_disposable_target_is_accepted(tmp_path: Path) -> None:
    settings, env = _valid_disposable_setup(tmp_path)
    identity = validate_disposable_target(settings, expected_role="test", env=env)
    assert identity.run_id == "abc12345"
    assert identity.test_database == "school_erp_v_abc12345_test"


def test_missing_disposable_authorization_is_refused(tmp_path: Path) -> None:
    settings, env = _valid_disposable_setup(tmp_path)
    env.pop("SCHOOL_ERP_DISPOSABLE")
    with pytest.raises(UnsafeTargetError, match="SCHOOL_ERP_DISPOSABLE=1"):
        validate_disposable_target(settings, expected_role="test", env=env)


def test_persistent_port_3306_is_refused(tmp_path: Path) -> None:
    settings, env = _valid_disposable_setup(tmp_path)
    with pytest.raises(UnsafeTargetError, match="3306"):
        validate_disposable_target(replace(settings, port=3306), expected_role="test", env=env)


def test_persistent_container_identity_is_refused(tmp_path: Path) -> None:
    settings, env = _valid_disposable_setup(tmp_path)
    env["SCHOOL_ERP_CONTAINER"] = "school-erp-mariadb"
    with pytest.raises(UnsafeTargetError, match="school-erp-mariadb"):
        validate_disposable_target(settings, expected_role="test", env=env)


@pytest.mark.parametrize("db_name", ["school_erp_dev", "school_erp_test"])
def test_persistent_database_names_are_refused(tmp_path: Path, db_name: str) -> None:
    settings, env = _valid_disposable_setup(tmp_path)
    with pytest.raises(UnsafeTargetError, match="persistent database"):
        validate_disposable_target(replace(settings, database=db_name), expected_role="test", env=env)


def test_mismatched_app_and_migration_targets_are_refused(tmp_path: Path) -> None:
    settings, _ = _valid_disposable_setup(tmp_path)
    other = replace(settings, database="school_erp_v_abc12345_dev")
    with pytest.raises(UnsafeTargetError, match="mismatched connection targets"):
        validate_settings_consistency(settings, other)


def test_disposable_marker_combined_with_persistent_target_is_refused(tmp_path: Path) -> None:
    identity_file = tmp_path / "disposable-env.json"
    identity_file.write_text(
        json.dumps(
            {
                "run_id": "abc12345",
                "env_class": EnvironmentClass.DISPOSABLE_VERIFICATION.value,
                "container": "school-erp-mariadb",
                "volume": "school-erp-mariadb-data",
                "host": "127.0.0.1",
                "port": 3306,
                "dev_database": "school_erp_dev",
                "test_database": "school_erp_test",
            }
        ),
        encoding="utf-8",
    )
    settings = DatabaseSettings("127.0.0.1", 3306, "school_erp_test", "u", "p")
    env = {
        "SCHOOL_ERP_ENV_CLASS": EnvironmentClass.DISPOSABLE_VERIFICATION.value,
        "SCHOOL_ERP_DISPOSABLE": "1",
        "SCHOOL_ERP_RUN_DB_TESTS": "1",
        "SCHOOL_ERP_CONTAINER": "school-erp-mariadb",
        "SCHOOL_ERP_DISPOSABLE_RUN_ID": "abc12345",
        "SCHOOL_ERP_DISPOSABLE_IDENTITY_FILE": str(identity_file),
    }
    with pytest.raises(UnsafeTargetError):
        validate_disposable_target(settings, expected_role="test", env=env)


@pytest.mark.parametrize("raw_class", ["", "unknown_env", "local"])
def test_unknown_environment_classification_is_refused(tmp_path: Path, raw_class: str) -> None:
    settings, env = _valid_disposable_setup(tmp_path)
    if raw_class:
        env["SCHOOL_ERP_ENV_CLASS"] = raw_class
    else:
        env.pop("SCHOOL_ERP_ENV_CLASS")
    with pytest.raises(DatabaseConfigError):
        environment_class(env)
    with pytest.raises(UnsafeTargetError):
        validate_disposable_target(settings, expected_role="test", env=env)


def test_incorrect_disposable_run_identity_is_refused(tmp_path: Path) -> None:
    settings, env = _valid_disposable_setup(tmp_path)
    env["SCHOOL_ERP_DISPOSABLE_RUN_ID"] = "wrong999"
    with pytest.raises(UnsafeTargetError, match="run_id mismatch"):
        validate_disposable_target(settings, expected_role="test", env=env)


@pytest.mark.parametrize(
    "env_class, db_name",
    [
        (EnvironmentClass.PERSISTENT_LOCAL_DEV.value, "school_erp_dev"),
        (EnvironmentClass.PERSISTENT_LOCAL_TEST.value, "school_erp_test"),
        (EnvironmentClass.STAGING.value, "school_erp_staging"),
        (EnvironmentClass.PRODUCTION.value, "school_erp_prod"),
    ],
)
def test_secondary_migration_path_refuses_persistent_or_unapproved_targets(
    env_class: str, db_name: str
) -> None:
    settings = DatabaseSettings("127.0.0.1", 3306, db_name, "school_erp_migrator", "p")
    env = {"SCHOOL_ERP_ENV_CLASS": env_class}
    with pytest.raises(UnsafeTargetError, match="Refusing to migrate"):
        validate_migration_target(settings, env=env)


def test_mariadb_1020_error_123_maps_to_concurrent_update() -> None:
    assert 1020 in RETRYABLE

    class _FakeOrig(Exception):
        pass

    class _FakeSession:
        def in_transaction(self) -> bool:
            return False

        def begin(self):
            return self

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    orig = _FakeOrig(1020, "Record has changed since last read in table 'user_invitation'")
    with pytest.raises(ConcurrentUpdate, match="busy"):
        with service_transaction(_FakeSession()):  # type: ignore[arg-type]
            raise OperationalError("SELECT ... FOR UPDATE", {}, orig)
