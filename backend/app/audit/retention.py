"""How long audit history is planned to be kept (M1A-CLOSE-03).

**Provisional planning period, not a verified legal requirement.** Indian law,
including DPDP, other statutory periods, the record's category, data minimisation,
legal holds and approved customer or platform policies may require longer or shorter.
Legal review is outstanding.

Nothing here deletes, archives or schedules anything, and no database account used by
the application can. Category comes from the table a record is in, and the policy
version from its ``occurred_at``, so existing records need no new columns. A later
policy is added as a new entry; entries are never edited.

Not designed yet: finer categories (by ``action_code`` and ``category``), legal holds,
per-customer periods, and any process that acts when a period ends.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.audit.models import (
    AuditEvent,
    PlatformAuditEvent,
    PlatformSecurityEvent,
    SecurityEvent,
)


@dataclass(frozen=True)
class RetentionPolicy:
    version: str
    effective_from: datetime  # UTC, like occurred_at
    years: int
    legally_verified: bool


# Oldest first. The first entry also covers everything recorded before it.
POLICIES = (
    RetentionPolicy("PROVISIONAL-2026-12", datetime(2026, 12, 1), 7, legally_verified=False),
)

CATEGORIES = {
    AuditEvent.__tablename__: "TENANT_BUSINESS",
    SecurityEvent.__tablename__: "TENANT_SECURITY",
    PlatformAuditEvent.__tablename__: "PLATFORM_BUSINESS",
    PlatformSecurityEvent.__tablename__: "PLATFORM_SECURITY",
}


def classify(table: str, occurred_at: datetime) -> tuple[str, RetentionPolicy]:
    """The category of a record and the policy version that applies to it."""
    applicable = [p for p in POLICIES if p.effective_from <= occurred_at]
    return CATEGORIES[table], applicable[-1] if applicable else POLICIES[0]
