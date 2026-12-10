"""The schema as MariaDB actually holds it."""

import pytest
from org_support import Sessions, assign, make_tenant
from sqlalchemy import Engine, bindparam, inspect, text
from sqlalchemy.exc import IntegrityError, OperationalError

pytestmark = pytest.mark.integration

TABLES = ("organization", "school", "campus", "school_campus_assignment")


def test_keys_and_indexes(migrator_engine: Engine) -> None:
    schema = inspect(migrator_engine)
    for table in TABLES:
        assert schema.get_pk_constraint(table)["constrained_columns"] == ["id"]

    foreign_keys = {
        table: {
            (tuple(key["constrained_columns"]), key["referred_table"],
             tuple(key["referred_columns"]))
            for key in schema.get_foreign_keys(table)
        }
        for table in TABLES
    }
    assert foreign_keys == {
        "organization": set(),
        "school": {
            (("organization_id",), "organization", ("id",)),
            (
                ("organization_id", "organization_type"),
                "organization",
                ("id", "organization_type"),
            ),
        },
        "campus": {(("organization_id",), "organization", ("id",))},
        "school_campus_assignment": {
            (("organization_id", "school_id"), "school", ("organization_id", "id")),
            (("organization_id", "campus_id"), "campus", ("organization_id", "id")),
        },
    }

    def indexes(table: str, unique: bool) -> set[tuple[str, ...]]:
        return {
            tuple(index["column_names"])
            for index in schema.get_indexes(table)
            if bool(index["unique"]) is unique
        }

    assert indexes("school", True) == {
        ("organization_id", "school_code"),
        ("organization_id", "id"),
        # FOUNDATION-FIX-001 F-10: one school per standalone-school organization.
        ("organization_id", "standalone_slot"),
    }
    assert indexes("campus", True) == {
        ("organization_id", "campus_code"),
        ("organization_id", "id"),
    }
    assignment = "school_campus_assignment"
    assert indexes(assignment, True) == {
        ("organization_id", "school_id", "id"),
        ("organization_id", "school_id", "campus_id", "open_marker"),
    }
    assert indexes(assignment, False) == {
        ("organization_id", "school_id", "campus_id", "starts_on"),
        ("organization_id", "campus_id"),
    }


def test_storage_and_tenant_columns(migrator_engine: Engine) -> None:
    with migrator_engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT table_name, engine, table_collation FROM information_schema.tables"
                " WHERE table_schema = DATABASE() AND table_name IN :names"
            ).bindparams(bindparam("names", expanding=True)),
            {"names": list(TABLES)},
        ).all()
    assert sorted(rows) == sorted((t, "InnoDB", "utf8mb4_unicode_ci") for t in TABLES)
    schema = inspect(migrator_engine)
    for table in TABLES[1:]:
        columns = {c["name"]: c for c in schema.get_columns(table)}
        assert columns["organization_id"]["nullable"] is False


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE organization SET status = 'DELETED'",
        "UPDATE school SET status = 'active'",
        "UPDATE school SET status = 'ACTIVE '",
        "UPDATE campus SET status = 'CANCELLED'",
        "UPDATE school_campus_assignment SET status = 'INACTIVE'",
        "UPDATE school SET school_code = '   '",
        "UPDATE campus SET name = ''",
        "UPDATE school_campus_assignment SET ends_on = starts_on",
        "UPDATE campus SET address_json = 'not json'",
    ],
)
def test_database_rejects_invalid_values(
    sessions: Sessions, app_engine: Engine, migrator_engine: Engine, statement: str
) -> None:
    tenant = make_tenant(sessions, "A")
    with app_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO school_campus_assignment (organization_id, school_id, campus_id,"
                " starts_on, status, row_version) VALUES (:o, :s, :c, '2026-04-01', 'ACTIVE', 1)"
            ),
            {"o": tenant.organization.id, "s": tenant.schools[0].id, "c": tenant.campuses[0].id},
        )
    with pytest.raises((IntegrityError, OperationalError)) as error:
        # The migrator: constraints must hold even for an account allowed to write.
        with migrator_engine.begin() as connection:
            connection.execute(text(statement))
    assert error.value.orig.args[0] == 4025, error.value.orig


def test_database_allows_one_open_active_assignment_per_pair(
    sessions: Sessions, app_engine: Engine
) -> None:
    tenant = make_tenant(sessions, "A")
    insert = text(
        "INSERT INTO school_campus_assignment (organization_id, school_id, campus_id,"
        " starts_on, status, row_version) VALUES (:o, :s, :c, :day, :status, 1)"
    )
    pair = {"o": tenant.organization.id, "s": tenant.schools[0].id, "c": tenant.campuses[0].id}
    with app_engine.begin() as connection:
        connection.execute(insert, pair | {"day": "2026-04-01", "status": "ACTIVE"})
        connection.execute(insert, pair | {"day": "2026-04-01", "status": "CANCELLED"})
    with pytest.raises(IntegrityError) as error:
        with app_engine.begin() as connection:
            connection.execute(insert, pair | {"day": "2027-04-01", "status": "ACTIVE"})
    assert error.value.orig.args[0] == 1062


def test_database_refuses_to_delete_referenced_history(
    sessions: Sessions, migrator_engine: Engine
) -> None:
    tenant = make_tenant(sessions, "A")
    assign(sessions, tenant, 0, 0, "2026-04-01")
    assign(sessions, tenant, 1, 1, "2026-04-01")
    # Even the schema owner cannot remove a parent that history refers to.
    for table in ("organization", "school", "campus"):
        with pytest.raises(IntegrityError) as error:
            with migrator_engine.begin() as connection:
                connection.execute(text(f"DELETE FROM {table}"))
        assert error.value.orig.args[0] == 1451
