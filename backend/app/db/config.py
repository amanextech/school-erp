"""Database settings read from the environment.

Three identities, configured separately:

* application: reads, and writes ordinary school data;
* authority: the only one that can write who may do what;
* migrator: schema changes and platform tooling. The application never has it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy.engine import URL


class EnvironmentClass(StrEnum):
    """Explicit database environment classification (INC-001)."""

    PERSISTENT_LOCAL_DEV = "persistent_local_dev"
    PERSISTENT_LOCAL_TEST = "persistent_local_test"
    DISPOSABLE_VERIFICATION = "disposable_verification"
    STAGING = "staging"
    PRODUCTION = "production"


class DatabaseConfigError(RuntimeError):
    """Configuration is missing or invalid. Messages never include values of secrets."""


def environment_class(env: Mapping[str, str] | None = None) -> EnvironmentClass:
    """Return the validated environment classification, failing closed if missing or unknown."""
    env = os.environ if env is None else env
    raw = env.get("SCHOOL_ERP_ENV_CLASS", "").strip()
    if not raw:
        raise DatabaseConfigError("Missing database environment classification: SCHOOL_ERP_ENV_CLASS")
    try:
        return EnvironmentClass(raw)
    except ValueError as error:
        allowed = ", ".join(item.value for item in EnvironmentClass)
        raise DatabaseConfigError(
            f"Unknown SCHOOL_ERP_ENV_CLASS {raw!r}; expected one of: {allowed}"
        ) from error


@dataclass(frozen=True, slots=True)
class DatabaseSettings:
    host: str
    port: int
    database: str
    user: str
    password: str = field(repr=False)

    def url(self) -> URL:
        # URL.create escapes special characters and masks the password when printed.
        return URL.create(
            "mariadb+pymysql",
            username=self.user,
            password=self.password,
            host=self.host,
            port=self.port,
            database=self.database,
            query={"charset": "utf8mb4"},
        )


def app_settings(env: Mapping[str, str] | None = None) -> DatabaseSettings:
    return _settings(env, "SCHOOL_ERP_DB_APP_USER", "SCHOOL_ERP_DB_APP_PASSWORD")


def authority_settings(env: Mapping[str, str] | None = None) -> DatabaseSettings:
    return _settings(env, "SCHOOL_ERP_DB_AUTHORITY_USER", "SCHOOL_ERP_DB_AUTHORITY_PASSWORD")


def migrator_settings(env: Mapping[str, str] | None = None) -> DatabaseSettings:
    return _settings(env, "SCHOOL_ERP_DB_MIGRATOR_USER", "SCHOOL_ERP_DB_MIGRATOR_PASSWORD")


def _settings(
    env: Mapping[str, str] | None, user_key: str, password_key: str
) -> DatabaseSettings:
    env = os.environ if env is None else env
    keys = (
        "SCHOOL_ERP_DB_HOST",
        "SCHOOL_ERP_DB_PORT",
        "SCHOOL_ERP_DB_NAME",
        user_key,
        password_key,
    )
    missing = [key for key in keys if not env.get(key)]
    if missing:
        raise DatabaseConfigError(f"Missing database configuration: {', '.join(missing)}")

    host, raw_port, database, user, password = (env[key] for key in keys)
    if not raw_port.isdecimal() or not 0 < int(raw_port) < 65536:
        raise DatabaseConfigError("SCHOOL_ERP_DB_PORT must be a port number.")

    return DatabaseSettings(host, int(raw_port), database, user, password)
