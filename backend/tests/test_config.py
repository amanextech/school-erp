import pytest

from app.db.config import DatabaseConfigError, app_settings, migrator_settings
from app.db.engine import create_database_engine

SECRET = "p@ss:/word?#"
ENV = {
    "SCHOOL_ERP_DB_HOST": "127.0.0.1",
    "SCHOOL_ERP_DB_PORT": "3306",
    "SCHOOL_ERP_DB_NAME": "school_erp_dev",
    "SCHOOL_ERP_DB_APP_USER": "school_erp_app",
    "SCHOOL_ERP_DB_APP_PASSWORD": SECRET,
}


def test_missing_configuration_names_the_variables() -> None:
    with pytest.raises(DatabaseConfigError) as error:
        app_settings({})
    assert "SCHOOL_ERP_DB_APP_PASSWORD" in str(error.value)


def test_application_credentials_do_not_serve_migrations() -> None:
    with pytest.raises(DatabaseConfigError) as error:
        migrator_settings(ENV)
    assert "SCHOOL_ERP_DB_MIGRATOR_PASSWORD" in str(error.value)
    assert SECRET not in str(error.value)


@pytest.mark.parametrize("port", ["abc", "0", "70000", "-1"])
def test_invalid_port_is_rejected(port: str) -> None:
    with pytest.raises(DatabaseConfigError):
        app_settings(ENV | {"SCHOOL_ERP_DB_PORT": port})


def test_password_is_escaped_and_never_printed() -> None:
    settings = app_settings(ENV)
    engine = create_database_engine(settings)  # builds without connecting
    assert settings.url().password == SECRET
    for printed in (repr(settings), str(settings.url()), repr(settings.url()), repr(engine)):
        assert SECRET not in printed
    engine.dispose()
