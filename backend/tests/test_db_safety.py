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


# -- UAT-AD-003, R1-02, R2-01 & R2-02: Guarded staging migration approval -----


def _write_backup_and_release_fixtures(
    tmp_path: Path,
    *,
    backup_name: str = "school_erp_uat-20261222.sql.zst",
    backup_bytes: bytes = b"synthetic-mariadb-dump-content" * 64,
    release_sha: str = "f4f3ab389151e3df2c0f0fbf84bf417a6acb6829",
    write_sidecar: bool = True,
    sidecar_overrides: dict[str, object] | None = None,
) -> tuple[Path, str, Path]:
    import hashlib

    backup_path = tmp_path / backup_name
    backup_path.write_bytes(backup_bytes)
    sha256 = hashlib.sha256(backup_bytes).hexdigest()
    if write_sidecar:
        meta: dict[str, object] = {
            "database": "school_erp_uat",
            "host": "mariadb-uat",
            "port": 3306,
            "target_revision": "0047",
            "sha256": sha256,
        }
        if sidecar_overrides:
            meta.update(sidecar_overrides)
        Path(f"{backup_path}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    release_path = tmp_path / "release-identity.json"
    release_path.write_text(json.dumps({"source_revision": release_sha}), encoding="utf-8")
    return backup_path, sha256, release_path


def _valid_staging_manifest_payload(
    *,
    backup_location: str = "/var/backups/veenakshara/school_erp_uat-20261222.sql.zst",
    backup_sha256: str = "a" * 64,
    source_revision: str = "f4f3ab389151e3df2c0f0fbf84bf417a6acb6829",
) -> dict[str, object]:
    return {
        "environment": "staging",
        "database": "school_erp_uat",
        "host": "mariadb-uat",
        "port": 3306,
        "target_revision": "0047",
        "backup_location": backup_location,
        "backup_sha256": backup_sha256,
        "approver": "product-owner@amanex.example",
        "approved_at": "2026-12-22T09:00:00Z",
        "expires_at": "2099-12-22T12:00:00Z",
        "source_revision": source_revision,
    }


def _valid_staging_migration_setup(
    tmp_path: Path,
    *,
    manifest_overrides: dict[str, object] | None = None,
    backup_bytes: bytes = b"synthetic-mariadb-dump-content" * 64,
    backup_name: str = "school_erp_uat-20261222.sql.zst",
    write_sidecar: bool = True,
    sidecar_overrides: dict[str, object] | None = None,
    release_sha: str = "f4f3ab389151e3df2c0f0fbf84bf417a6acb6829",
) -> tuple[DatabaseSettings, dict[str, str], Path]:
    backup_path, sha256, release_path = _write_backup_and_release_fixtures(
        tmp_path,
        backup_name=backup_name,
        backup_bytes=backup_bytes,
        release_sha=release_sha,
        write_sidecar=write_sidecar,
        sidecar_overrides=sidecar_overrides,
    )
    payload = _valid_staging_manifest_payload(
        backup_location=str(backup_path),
        backup_sha256=sha256,
        source_revision="f4f3ab389151e3df2c0f0fbf84bf417a6acb6829",
    )
    if manifest_overrides:
        payload.update(manifest_overrides)
    manifest_path = tmp_path / "staging-approval.json"
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    settings = DatabaseSettings(
        host="mariadb-uat",
        port=3306,
        database="school_erp_uat",
        user="school_erp_migrator",
        password="synthetic-test-password",
    )
    env = {
        "SCHOOL_ERP_ENV": "staging",
        "SCHOOL_ERP_ENV_CLASS": EnvironmentClass.STAGING.value,
        "SCHOOL_ERP_STAGING_MIGRATION_APPROVED": "1",
        "SCHOOL_ERP_STAGING_MIGRATION_TARGET": "school_erp_uat",
        "SCHOOL_ERP_STAGING_MIGRATION_HOST": "mariadb-uat",
        "SCHOOL_ERP_STAGING_BACKUP_VERIFIED": "1",
        "SCHOOL_ERP_STAGING_BACKUP_REFERENCE": "uat-backup-20261222",
        "SCHOOL_ERP_STAGING_APPROVAL_MANIFEST": str(manifest_path),
        "SCHOOL_ERP_RELEASE_IDENTITY_FILE": str(release_path),
    }
    return settings, env, manifest_path


def test_valid_staging_migration_target_is_accepted(tmp_path: Path) -> None:
    settings, env, _ = _valid_staging_migration_setup(tmp_path)
    approval = validate_migration_target(settings, env=env)
    assert approval is not None
    assert approval.database == "school_erp_uat"
    assert approval.target_revision == "0047"
    assert len(approval.backup_sha256) == 64


@pytest.mark.parametrize(
    "mutator, match",
    [
        (lambda s, e: (s, {**e, "SCHOOL_ERP_ENV": "development"}), "SCHOOL_ERP_ENV"),
        (lambda s, e: (s, {k: v for k, v in e.items() if k != "SCHOOL_ERP_ENV"}), "SCHOOL_ERP_ENV"),
        (lambda s, e: (replace(s, database="school_erp_dev"), e), "persistent local database"),
        (lambda s, e: (replace(s, database="school_erp_test"), e), "persistent local database"),
        (lambda s, e: (replace(s, user="school_erp_app"), e), "school_erp_migrator"),
        (lambda s, e: (s, {k: v for k, v in e.items() if k != "SCHOOL_ERP_STAGING_MIGRATION_APPROVED"}), "APPROVED=1"),
        (lambda s, e: (s, {**e, "SCHOOL_ERP_STAGING_MIGRATION_TARGET": "other_db"}), "target mismatch"),
        (lambda s, e: (s, {k: v for k, v in e.items() if k != "SCHOOL_ERP_STAGING_MIGRATION_TARGET"}), "MIGRATION_TARGET"),
        (lambda s, e: (s, {**e, "SCHOOL_ERP_STAGING_MIGRATION_HOST": "wrong-host"}), "host mismatch"),
        (lambda s, e: (s, {k: v for k, v in e.items() if k != "SCHOOL_ERP_STAGING_MIGRATION_HOST"}), "MIGRATION_HOST"),
        (lambda s, e: (s, {k: v for k, v in e.items() if k != "SCHOOL_ERP_STAGING_BACKUP_VERIFIED"}), "BACKUP_VERIFIED=1"),
        (lambda s, e: (s, {k: v for k, v in e.items() if k != "SCHOOL_ERP_STAGING_BACKUP_REFERENCE"}), "BACKUP_REFERENCE"),
        (lambda s, e: (s, {**e, "SCHOOL_ERP_STAGING_BACKUP_REFERENCE": "   "}), "BACKUP_REFERENCE"),
        (lambda s, e: (s, {k: v for k, v in e.items() if k != "SCHOOL_ERP_STAGING_APPROVAL_MANIFEST"}), "APPROVAL_MANIFEST"),
        (lambda s, e: (s, {**e, "SCHOOL_ERP_ENV_CLASS": EnvironmentClass.PRODUCTION.value}), "deployment migrations are not enabled"),
    ],
)
def test_staging_migration_guard_fails_closed(tmp_path: Path, mutator, match: str) -> None:
    settings, env, _ = _valid_staging_migration_setup(tmp_path)
    bad_settings, bad_env = mutator(settings, env)
    with pytest.raises(UnsafeTargetError, match=match):
        validate_migration_target(bad_settings, env=bad_env)


@pytest.mark.parametrize(
    "overrides, match",
    [
        ({"environment": "production"}, "environment"),
        ({"database": "wrong_db"}, "database"),
        ({"host": "other-host"}, "host"),
        ({"port": 3307}, "port"),
        ({"port": "3306"}, "port must be an integer"),
        ({"backup_sha256": "not-a-sha256"}, "backup_sha256"),
        ({"target_revision": "head"}, "target_revision"),
        ({"approved_at": "2026-12-22T09:00:00"}, "timezone"),
        ({"approved_at": "2099-01-01T00:00:00Z"}, "future"),
        ({"expires_at": "2020-01-01T00:00:00Z"}, "expires_at must be after approved_at"),
        ({"expires_at": "2026-12-22T10:00:00Z"}, "expired"),
        ({"approver": ""}, "missing approver"),
        ({"source_revision": ""}, "missing source_revision"),
    ],
)
def test_staging_approval_manifest_rejects_invalid_evidence(
    tmp_path: Path, overrides: dict[str, object], match: str
) -> None:
    settings, env, _ = _valid_staging_migration_setup(tmp_path, manifest_overrides=overrides)
    with pytest.raises(UnsafeTargetError, match=match):
        validate_migration_target(settings, env=env)


def test_staging_approval_manifest_rejects_missing_and_malformed_files(tmp_path: Path) -> None:
    settings, env, manifest_path = _valid_staging_migration_setup(tmp_path)
    manifest_path.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(UnsafeTargetError, match="malformed"):
        validate_migration_target(settings, env=env)

    manifest_path.unlink()
    with pytest.raises(UnsafeTargetError, match="does not exist"):
        validate_migration_target(settings, env=env)


def test_staging_backup_verification_rejects_missing_empty_mismatched_and_wrong_db(tmp_path: Path) -> None:
    # Missing backup file even with SCHOOL_ERP_STAGING_BACKUP_VERIFIED=1
    missing_dir = tmp_path / "missing"
    missing_dir.mkdir()
    settings, env, _ = _valid_staging_migration_setup(
        missing_dir,
        manifest_overrides={"backup_location": str(missing_dir / "gone.sql.zst")},
    )
    with pytest.raises(UnsafeTargetError, match="backup artifact does not exist"):
        validate_migration_target(settings, env=env)

    # Empty backup file
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    settings, env, _ = _valid_staging_migration_setup(empty_dir, backup_bytes=b"")
    with pytest.raises(UnsafeTargetError, match="backup artifact is empty"):
        validate_migration_target(settings, env=env)

    # Mismatched SHA-256 (sidecar disagrees with manifest)
    bad_sha_dir = tmp_path / "bad_sha"
    bad_sha_dir.mkdir()
    settings, env, _ = _valid_staging_migration_setup(
        bad_sha_dir,
        manifest_overrides={"backup_sha256": "b" * 64},
    )
    with pytest.raises(UnsafeTargetError, match="backup metadata sha256 does not match"):
        validate_migration_target(settings, env=env)

    # Mismatched streaming SHA-256 (tampered backup file with matching filename, no sidecar)
    tampered_dir = tmp_path / "tampered"
    tampered_dir.mkdir()
    settings, env, _ = _valid_staging_migration_setup(
        tampered_dir,
        write_sidecar=False,
        manifest_overrides={"backup_sha256": "c" * 64},
    )
    with pytest.raises(UnsafeTargetError, match="SHA-256 digest does not match"):
        validate_migration_target(settings, env=env)

    # Sidecar wrong database
    wrong_db_dir = tmp_path / "wrong_db"
    wrong_db_dir.mkdir()
    settings, env, _ = _valid_staging_migration_setup(
        wrong_db_dir,
        sidecar_overrides={"database": "other_database"},
    )
    with pytest.raises(UnsafeTargetError, match="backup metadata database mismatch"):
        validate_migration_target(settings, env=env)

    # No sidecar and filename does not reference intended database
    no_sidecar_dir = tmp_path / "no_sidecar"
    no_sidecar_dir.mkdir()
    settings, env, _ = _valid_staging_migration_setup(
        no_sidecar_dir,
        backup_name="unrelated-dump.sql.zst",
        write_sidecar=False,
    )
    with pytest.raises(UnsafeTargetError, match="does not reference database"):
        validate_migration_target(settings, env=env)


def test_staging_release_identity_verification_rejects_missing_and_mismatched(tmp_path: Path) -> None:
    ok_dir = tmp_path / "ok"
    ok_dir.mkdir()
    settings, env, _ = _valid_staging_migration_setup(ok_dir)
    env_missing = {k: v for k, v in env.items() if k != "SCHOOL_ERP_RELEASE_IDENTITY_FILE"}
    with pytest.raises(UnsafeTargetError, match="SCHOOL_ERP_RELEASE_IDENTITY_FILE"):
        validate_migration_target(settings, env=env_missing)

    wrong_rel_dir = tmp_path / "wrong_rel"
    wrong_rel_dir.mkdir()
    settings, env, _ = _valid_staging_migration_setup(
        wrong_rel_dir,
        release_sha="0000000000000000000000000000000000000000",
    )
    with pytest.raises(UnsafeTargetError, match="source_revision does not match"):
        validate_migration_target(settings, env=env)
