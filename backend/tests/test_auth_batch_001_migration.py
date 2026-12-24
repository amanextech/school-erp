"""Populated 0051 -> 0052 rehearsal: session-bound verification codes."""

from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import Engine, text
from sqlalchemy.exc import DatabaseError

from app.db.config import DatabaseSettings
from tests.test_db_migrations import _head_config, _reset_disposable_schema, _revisions

pytestmark = pytest.mark.integration

_CODE = (
    "INSERT INTO email_otp_challenge (id, purpose, email, user_id, {extra}otp_salt, otp_hmac,"
    " status, attempts_used, max_attempts, expires_at, resend_available_at, row_version)"
    " VALUES ({id}, '{purpose}', 'a@synthetic.test', 5, {values}'s', 'h', 'PENDING', 0, 5,"
    " UTC_TIMESTAMP(6) + INTERVAL 10 MINUTE, UTC_TIMESTAMP(6), 1)"
)


def _run(engine: Engine, *statements: str) -> None:
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))


def test_0052_keeps_existing_codes_and_enforces_session_binding(
    migrator_test_settings: DatabaseSettings, migrator_engine: Engine
) -> None:
    cfg = _head_config(migrator_test_settings)
    _reset_disposable_schema(migrator_engine)
    try:
        command.upgrade(cfg, "0051")
        _run(
            migrator_engine,
            "INSERT INTO user_account (id, account_status, row_version) VALUES (5, 'ACTIVE', 1)",
            _CODE.format(id=1, purpose="LOGIN", extra="", values=""),
        )
        command.upgrade(cfg, "0052")
        assert _revisions(migrator_engine) == ["0052"]
        with migrator_engine.connect() as conn:
            assert conn.execute(
                text("SELECT purpose, status, session_id FROM email_otp_challenge WHERE id = 1")
            ).one() == ("LOGIN", "PENDING", None)
        # A reauthentication code cannot exist without the session it belongs to.
        with pytest.raises(DatabaseError):
            _run(migrator_engine, _CODE.format(id=2, purpose="REAUTH", extra="", values=""))
        with pytest.raises(DatabaseError):
            _run(
                migrator_engine,
                _CODE.format(id=3, purpose="REAUTH", extra="session_id, ", values="999, "),
            )
        command.downgrade(cfg, "0051")
        assert _revisions(migrator_engine) == ["0051"]
        command.upgrade(cfg, "head")
        command.check(cfg)
    finally:
        _reset_disposable_schema(migrator_engine)
        command.upgrade(cfg, "head")
