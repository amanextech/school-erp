"""Put records written by today's application into an older schema, for migration tests.

A disposable database cannot be downgraded from head past 0044 (RISK-RBAC-001), and the
application cannot write to an older schema. So the records are written at head, read back,
and loaded into a schema built by upgrading an empty database to the wanted revision.

Only what the old schema can hold is loaded: tables and columns added later are left out, and
role grants of permissions added later are dropped. Every other row must arrive unchanged.
"""

from __future__ import annotations

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, text

from tests.test_db_migrations import _reset_disposable_schema, _tables

# Written by the migrations themselves; the historical revision's own content is kept.
MIGRATION_OWNED = ("alembic_version", "permission", "authorization_clock")


def stored_columns(connection: Connection, table: str) -> list[str]:
    return list(
        connection.execute(
            text(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE()"
                " AND TABLE_NAME = :t AND (GENERATION_EXPRESSION IS NULL OR GENERATION_EXPRESSION = '')"
                " ORDER BY ORDINAL_POSITION"
            ),
            {"t": table},
        ).scalars()
    )


def read_records(engine: Engine) -> dict[str, list[dict]]:
    with engine.connect() as connection:
        records = {}
        for table in sorted(_tables(engine)):
            names = ", ".join(f"`{c}`" for c in stored_columns(connection, table))
            records[table] = [dict(r) for r in connection.execute(text(f"SELECT {names} FROM `{table}`")).mappings()]
    return records


def build_historical(engine: Engine, config: Config, revision: str, records: dict[str, list[dict]]) -> None:
    """Rebuild the disposable database at ``revision`` holding ``records`` (read at head)."""
    _reset_disposable_schema(engine)
    command.upgrade(config, revision)
    present = _tables(engine)
    for table, rows in records.items():
        if table in present and table not in MIGRATION_OWNED and rows:
            load_rows(engine, table, rows, records["permission"])
    assert_no_orphans(engine)


def load_rows(engine: Engine, table: str, rows: list[dict], head_permissions: list[dict]) -> None:
    """Insert the rows the table does not already hold, then prove each one reads back as written."""
    with engine.connect() as connection:
        columns = stored_columns(connection, table)
        if table == "role_permission":
            # Permission ids are matched by code; a permission the revision lacks cannot be granted.
            known = dict(connection.execute(text("SELECT code, id FROM permission")).all())
            codes = {p["id"]: p["code"] for p in head_permissions}
            rows = [
                {**r, "permission_id": known[codes[r["permission_id"]]]}
                for r in rows
                if codes[r["permission_id"]] in known
            ]
        select = text(f"SELECT {', '.join(f'`{c}`' for c in columns)} FROM `{table}`")
        held = {r["id"] for r in connection.execute(select).mappings()} if "id" in columns else set()
        missing = [{c: r[c] for c in columns if c in r} for r in rows if r.get("id") not in held]
        if missing:
            names = list(missing[0])
            # Parents may follow their children; assert_no_orphans checks the result.
            connection.execute(text("SET SESSION foreign_key_checks = 0"))
            try:
                connection.execute(
                    text(
                        f"INSERT INTO `{table}` ({', '.join(f'`{c}`' for c in names)})"
                        f" VALUES ({', '.join(f':{c}' for c in names)})"
                    ),
                    missing,
                )
            finally:
                connection.execute(text("SET SESSION foreign_key_checks = 1"))
        stored = [tuple(r[c] for c in names) for r in connection.execute(select).mappings()] if missing else []
        for row in missing:
            assert tuple(row[c] for c in names) in stored, f"{table}: a record did not load unchanged"
        connection.commit()


def assert_no_orphans(engine: Engine) -> None:
    """Every foreign key holds, although the load itself did not enforce them."""
    with engine.connect() as connection:
        keys: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
        for name, table, column, parent, parent_column in connection.execute(
            text(
                "SELECT CONSTRAINT_NAME, TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME"
                " FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA = DATABASE()"
                " AND REFERENCED_TABLE_NAME IS NOT NULL ORDER BY ORDINAL_POSITION"
            )
        ):
            keys.setdefault((name, table, parent), []).append((column, parent_column))
        assert keys, "no foreign keys found to check"
        for (name, table, parent), pairs in keys.items():
            filled = " AND ".join(f"c.`{a}` IS NOT NULL" for a, _ in pairs)
            joined = " AND ".join(f"p.`{b}` = c.`{a}`" for a, b in pairs)
            orphans = connection.scalar(
                text(
                    f"SELECT COUNT(*) FROM `{table}` c WHERE {filled}"
                    f" AND NOT EXISTS (SELECT 1 FROM `{parent}` p WHERE {joined})"
                )
            )
            assert orphans == 0, f"{table}: {orphans} rows break {name}"
