"""Column types and change metadata shared by the model modules."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, text
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, INTEGER, VARCHAR
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

TABLE_OPTIONS = {
    "mariadb_engine": "InnoDB",
    "mariadb_charset": "utf8mb4",
    "mariadb_collate": "utf8mb4_unicode_ci",
}

ID = BIGINT(unsigned=True)
# Binary and no-pad, so a CHECK accepts exactly the listed spellings.
STATUS = VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
INSTANT = DATETIME(fsp=6)

# The database clock, in UTC. Validity periods are compared against this only.
UTC_NOW = func.utc_timestamp(6)


class Created:
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True, sort_order=-1)
    created_at: Mapped[datetime] = mapped_column(
        INSTANT, server_default=text("CURRENT_TIMESTAMP(6)"), sort_order=1
    )


class Tracked(Created):
    """A mutable record with optimistic concurrency."""

    updated_at: Mapped[datetime] = mapped_column(
        INSTANT,
        server_default=text("CURRENT_TIMESTAMP(6)"),
        onupdate=func.current_timestamp(6),
        sort_order=2,
    )
    row_version: Mapped[int] = mapped_column(INTEGER(unsigned=True), sort_order=3)

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:
        # eager_defaults: no lazy reload (and no stray transaction) after commit.
        return {"version_id_col": cls.row_version, "eager_defaults": True}
