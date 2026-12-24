"""Populated 0052 -> 0053 rehearsal, plus the mobile code constraints carried from 0052 (L-3)."""

from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DatabaseError

from app.db.config import DatabaseSettings
from tests.test_auth_batch_001_migration import (
    _head_config,
    _reset_disposable_schema,
    _revisions,
    _run,
)

pytestmark = pytest.mark.integration

_MOBILE = (
    "INSERT INTO mobile_otp_challenge (id, purpose, mobile_number, user_id, {extra}otp_salt,"
    " otp_hmac, status, attempts_used, max_attempts, expires_at, resend_available_at,"
    " row_version) VALUES ({id}, '{purpose}', '+919876500000', 5, {values}'s', x'00', 'PENDING',"
    " 0, 5, UTC_TIMESTAMP(6) + INTERVAL 5 MINUTE, UTC_TIMESTAMP(6), 1)"
)


def test_0053_keeps_recovery_links_and_refuses_a_lossy_downgrade(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    cfg = _head_config(migrator_test_settings)
    _reset_disposable_schema(migrator_engine)
    try:
        command.upgrade(cfg, "0052")
        _run(
            migrator_engine,
            "INSERT INTO user_account (id, account_status, row_version) VALUES (5, 'ACTIVE', 1)",
            "INSERT INTO password_recovery_token (id, user_id, channel, token_hash, status,"
            " expires_at, cooldown_until, row_version) VALUES (1, 5, 'EMAIL', x'01', 'PENDING',"
            " UTC_TIMESTAMP(6) + INTERVAL 30 MINUTE, UTC_TIMESTAMP(6), 1)",
        )
        with pytest.raises(DatabaseError):  # a mobile reauthentication code needs its session
            _run(migrator_engine, _MOBILE.format(id=1, purpose="REAUTH", extra="", values=""))
        command.upgrade(cfg, "head")
        assert _revisions(migrator_engine) == ["0053"]
        command.check(cfg)
        with migrator_engine.connect() as conn:
            assert conn.execute(
                text("SELECT method, attempts_used, status FROM password_recovery_token")
            ).one() == ("LINK", 0, "PENDING")
        _run(
            migrator_engine,
            "INSERT INTO account_recovery_case (id, case_number, user_id, secret_hash, status,"
            " expires_at, row_version) VALUES (1, 'AR-AAAAAAAA', 5, x'02', 'REQUESTED',"
            " UTC_TIMESTAMP(6) + INTERVAL 1 DAY, 1)",
        )
        for bad in (
            "UPDATE account_recovery_case SET initiated_by_user_id = 5",  # the subject
            "UPDATE account_recovery_case SET approved_by_user_id = 5",
            "UPDATE password_recovery_token SET method = 'OTHER'",
        ):
            with pytest.raises(DatabaseError):
                _run(migrator_engine, bad)
        with pytest.raises(RuntimeError, match="Cannot downgrade 0053"):
            command.downgrade(cfg, "0052")
        _run(migrator_engine, "DELETE FROM account_recovery_case")
        command.downgrade(cfg, "0052")
        assert _revisions(migrator_engine) == ["0052"]
        # L-3: 0052 refuses to drop a mobile code that 0051 cannot represent.
        _run(
            migrator_engine,
            "INSERT INTO auth_session (id, user_id, token_hash, status, issued_at,"
            " last_activity_at, expires_at, row_version) VALUES (7, 5, x'07', 'ACTIVE',"
            " UTC_TIMESTAMP(6), UTC_TIMESTAMP(6), UTC_TIMESTAMP(6) + INTERVAL 1 HOUR, 1)",
            _MOBILE.format(id=2, purpose="REAUTH", extra="session_id, ", values="7, "),
        )
        with pytest.raises(RuntimeError, match="0052 downgrade refused"):
            command.downgrade(cfg, "0051")
        _run(migrator_engine, "DELETE FROM mobile_otp_challenge")
        command.upgrade(cfg, "head")
    finally:
        _reset_disposable_schema(migrator_engine)
        command.upgrade(cfg, "head")  # later tests in this process need the schema
