from dataclasses import replace

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from app.db.config import DatabaseSettings
from app.db.engine import create_database_engine

pytestmark = pytest.mark.integration


def test_server_identity_and_session_conventions(
    app_engine: Engine, app_test_settings: DatabaseSettings
) -> None:
    with app_engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT VERSION(), DATABASE(), CURRENT_USER(), @@session.time_zone,"
                " @@character_set_connection, @@collation_connection, @@collation_database"
            )
        ).one()
    version, database, user, time_zone, charset, collation, db_collation = row
    assert version.startswith("11.8.10-MariaDB")
    assert database == app_test_settings.database
    assert user.startswith("school_erp_app@")
    assert time_zone == "+00:00"
    assert charset == "utf8mb4"
    assert collation == db_collation == "utf8mb4_unicode_ci"


def test_migrator_connects_with_its_own_identity(migrator_engine: Engine) -> None:
    with migrator_engine.connect() as connection:
        assert connection.scalar(text("SELECT CURRENT_USER()")).startswith("school_erp_migrator@")


def test_gujarati_and_hindi_text_round_trips(app_engine: Engine, scratch_table: str) -> None:
    value = "વિદ્યાર્થી / विद्यार्थी / Student"
    with app_engine.begin() as connection:
        connection.execute(text(f"INSERT INTO {scratch_table} VALUES (1, :v)"), {"v": value})
    with app_engine.connect() as connection:
        assert connection.scalar(text(f"SELECT note FROM {scratch_table}")) == value


@pytest.mark.parametrize(
    "overrides",
    [{"password": "wrong-password-marker"}, {"port": 1}],
    ids=["wrong password", "nothing listening"],
)
def test_failed_connection_does_not_expose_the_password(
    app_test_settings: DatabaseSettings, overrides: dict
) -> None:
    settings = replace(app_test_settings, **overrides)
    engine = create_database_engine(settings)
    with pytest.raises(OperationalError) as error:
        engine.connect()
    engine.dispose()
    assert settings.password not in str(error.value)
    assert app_test_settings.password not in str(error.value)
