"""SQLAlchemy engine construction (synchronous)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, create_engine
from sqlalchemy.pool import NullPool

from app.db.config import DatabaseSettings


def create_database_engine(settings: DatabaseSettings, *, pooled: bool = True) -> Engine:
    """Build an engine. No connection is opened until first use.

    ``pooled=False`` is for migrations: one connection, and no read timeout that
    could cut a long schema change short.

    MariaDB 11.8 runs REPEATABLE READ with innodb_snapshot_isolation on, so a
    locking transaction can fail with error 1020 ("record has changed") and must
    then be retried as a whole by the service that owns it.
    """
    connect_args: dict[str, Any] = {
        "connect_timeout": 5,
        "collation": "utf8mb4_unicode_ci",
        # All DATETIME values are UTC by convention.
        "init_command": "SET time_zone = '+00:00'",
    }
    options: dict[str, Any] = {
        # Keeps bound values (possible personal data) out of errors and logs.
        "hide_parameters": True,
        "connect_args": connect_args,
    }
    if pooled:
        connect_args.update(read_timeout=30, write_timeout=30)
        options.update(
            pool_pre_ping=True,
            pool_recycle=1800,
            pool_size=5,
            max_overflow=5,
            pool_timeout=10,
        )
    else:
        options["poolclass"] = NullPool

    return create_engine(settings.url(), **options)
