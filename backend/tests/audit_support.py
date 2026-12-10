"""Reading event tables and forcing database failures, as the migrator, in tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager

from org_support import Sessions, sql
from sqlalchemy import Engine, text

from app.db.safety import PERSISTENT_DATABASES, load_disposable_identity


def events(sessions: Sessions, table: str = "audit_event", **where) -> list[dict]:
    rows = [dict(row._mapping) for row in sql(sessions, f"SELECT * FROM {table} ORDER BY id")]
    for row in rows:
        if row.get("changes_json") is not None:
            row["changes_json"] = json.loads(row["changes_json"])
    return [row for row in rows if all(row[name] == value for name, value in where.items())]


@contextmanager
def writes_failing(engine: Engine, table: str, condition: str) -> Iterator[None]:
    """Make the database refuse rows of ``table`` that break ``condition``. Test only."""
    with engine.begin() as connection:
        expected_db = load_disposable_identity().test_database
        current_db = connection.scalar(text("SELECT DATABASE()"))
        assert current_db == expected_db and current_db not in PERSISTENT_DATABASES
        connection.execute(
            text(f"ALTER TABLE {table} ADD CONSTRAINT ck_injected CHECK ({condition})")
        )
    try:
        yield
    finally:
        with engine.begin() as connection:
            connection.execute(text(f"ALTER TABLE {table} DROP CONSTRAINT ck_injected"))
