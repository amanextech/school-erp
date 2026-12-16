"""Independently callable maintenance for authentication challenges (AUTH-SEC-003 / F-10).

Expiry is enforced at the point of use: every verify path rejects a challenge whose
``expires_at`` has passed, whatever its stored status. This module only *tidies state* so
that expired rows do not linger as ``PENDING`` / ``PENDING_OTP``.

Properties:
* bounded: at most ``batch_size`` rows per table per call (call again until it returns 0);
* idempotent: only rows still pending and past expiry are touched; repeating is a no-op;
* concurrency-safe: rows are claimed with ``FOR UPDATE SKIP LOCKED`` inside one short
  transaction per table, so two concurrent runs never update the same row or block;
* non-destructive: it never deletes rows, never touches append-only audit events, and
  introduces no retention period. Row retention/deletion of expired records is a separate
  data-governance decision (OPEN, Product Owner) and is not implemented here;
* uses the database clock, like the rest of the authentication code.

Scheduler integration: no authorised scheduler/worker exists in this repository yet. The
approved MariaDB-backed Python scheduler should call :func:`expire_authentication_artifacts`
periodically (for example once a minute). Until then it can be run by hand:

    uv run python -m app.authn.maintenance [--batch-size 500]

It needs the authority database identity in the environment and creates no new
infrastructure.
"""

from __future__ import annotations

import argparse
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.authn.models import (
    ContactLinkChallenge,
    EmailOtpChallenge,
    EmailRegistrationIntent,
    MobileOtpChallenge,
    MobileRegistrationIntent,
    PasswordRecoveryToken,
)
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import InvalidInput

# (model, status that means "still usable if not expired")
_TARGETS: tuple[tuple[type, str], ...] = (
    (MobileOtpChallenge, "PENDING"),
    (EmailOtpChallenge, "PENDING"),
    (ContactLinkChallenge, "PENDING"),
    (PasswordRecoveryToken, "PENDING"),
    (MobileRegistrationIntent, "PENDING_OTP"),
    (EmailRegistrationIntent, "PENDING_OTP"),
)
MAX_BATCH = 5000


@authority_operation
def expire_authentication_artifacts(session: Session, *, batch_size: int = 500) -> dict[str, int]:
    """Move expired, still-pending challenges/tokens/intents to ``EXPIRED``.

    Returns ``{table_name: rows_expired}``. Repeat until every value is 0 to drain a backlog.
    """
    if not 1 <= batch_size <= MAX_BATCH:
        raise InvalidInput(f"batch_size must be between 1 and {MAX_BATCH}.")
    result: dict[str, int] = {}
    for model, pending_status in _TARGETS:
        with service_transaction(session):
            now = session.scalar(select(UTC_NOW))
            ids = list(
                session.scalars(
                    select(model.id)
                    .where(model.status == pending_status, model.expires_at <= now)
                    .order_by(model.id.asc())
                    .limit(batch_size)
                    .with_for_update(skip_locked=True)
                )
            )
            expired = 0
            if ids:
                outcome: Any = session.execute(
                    update(model)
                    .where(model.id.in_(ids), model.status == pending_status)
                    .values(status="EXPIRED", row_version=model.row_version + 1)
                    .execution_options(synchronize_session=False)
                )
                expired = int(outcome.rowcount or 0)
        result[model.__tablename__] = expired
    from app.authz.workspaces import cleanup_expired_workspace_contexts

    with service_transaction(session):
        result["workspace_context"] = cleanup_expired_workspace_contexts(
            session, batch_size=batch_size
        )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.authn.maintenance", description=__doc__)
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args(argv)
    from app.db.session import get_authority_session_factory

    with get_authority_session_factory()() as session:
        counts = expire_authentication_artifacts(session, batch_size=args.batch_size)
    for table, count in counts.items():
        print(f"{table}: {count} expired")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
