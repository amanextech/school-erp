"""Independently callable maintenance for authentication challenges (AUTH-SEC-003 / F-10).

Expiry is enforced at the point of use: every verify path rejects a challenge whose
``expires_at`` has passed, whatever its stored status. This module only *tidies state* so
that expired rows do not linger as ``PENDING`` / ``PENDING_OTP``.

Properties:
* bounded: at most ``batch_size`` rows per table per call (call again until it returns 0);
* idempotent: only rows still pending and past expiry are touched; repeating is a no-op;
* concurrency-safe: rows are claimed with ``FOR UPDATE SKIP LOCKED`` inside one short
  transaction per table, so two concurrent runs never update the same row or block;
* non-destructive: it never deletes rows and never touches audit events;
* uses the database clock, like the rest of the authentication code;
* every run is recorded as a security event (``auth.maintenance.run``) with rows processed
  or the failure type, readable at ``GET /platform/authentication-maintenance``.

AUTH-029: names, contacts and legal answers of expired or cancelled registrations, and the
contact held by their verification challenges, are overwritten 30 days after expiry or
cancellation (approved product default, subject to legal review before production).
``SCHOOL_ERP_REGISTRATION_PII_RETENTION_DAYS`` changes the period.

Scheduling: set ``SCHOOL_ERP_AUTH_MAINTENANCE_INTERVAL_SECONDS`` (at least 60) for the API
process to run it periodically, or schedule the command below with the host scheduler:

    uv run python -m app.authn.maintenance [--batch-size 500]

It needs the authority database identity in the environment and creates no new
infrastructure.
"""

from __future__ import annotations

import argparse
import logging
import os
import threading
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.audit.denials import record_auth_security_event
from app.audit.models import DENIED, SUCCESS
from app.audit.repository import MAINTENANCE_ACTION
from app.authn.models import (
    AccountActivation,
    AccountRecoveryCase,
    TransactionalOutbox,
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
    (AccountActivation, "PENDING"),
)
MAX_BATCH = 5000
logger = logging.getLogger("school_erp.maintenance")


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


PII_RETENTION_VAR = "SCHOOL_ERP_REGISTRATION_PII_RETENTION_DAYS"
INTERVAL_VAR = "SCHOOL_ERP_AUTH_MAINTENANCE_INTERVAL_SECONDS"
_REMOVED = "removed"


def _bounded_setting(name: str, *, minimum: int) -> int | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    if not raw.isdecimal() or int(raw) < minimum:
        raise InvalidInput(f"{name} must be a whole number of at least {minimum}.")
    return int(raw)


PII_RETENTION_DEFAULT_DAYS = 30


def pii_retention_days() -> int:
    return _bounded_setting(PII_RETENTION_VAR, minimum=1) or PII_RETENTION_DEFAULT_DAYS


def maintenance_interval_seconds() -> int | None:
    return _bounded_setting(INTERVAL_VAR, minimum=60)


def _remove_abandoned_registration_details(
    session: Session, *, days: int, batch_size: int
) -> int:
    """Overwrite personal details of registrations that expired more than ``days`` ago."""
    removed = 0
    for model, challenge, column, placeholder in (
        (MobileRegistrationIntent, MobileOtpChallenge, "mobile_number", "+00000000"),
        (EmailRegistrationIntent, EmailOtpChallenge, "email", "removed@invalid"),
    ):
        with service_transaction(session):
            cutoff = session.scalar(select(UTC_NOW)) - timedelta(days=days)
            ids = list(
                session.scalars(
                    select(model.id)
                    .where(
                        # A cancelled intent has no cancellation column: its last change
                        # is the cancellation.
                        or_(
                            and_(model.status == "EXPIRED", model.expires_at <= cutoff),
                            and_(model.status == "CANCELLED", model.updated_at <= cutoff),
                        ),
                        getattr(model, column) != placeholder,
                    )
                    .order_by(model.id.asc())
                    .limit(batch_size)
                    .with_for_update(skip_locked=True)
                )
            )
            if ids:
                session.execute(
                    update(model)
                    .where(model.id.in_(ids))
                    .values(
                        first_name=_REMOVED,
                        last_name=_REMOVED,
                        legal_acceptance_json=None,
                        row_version=model.row_version + 1,
                        **{column: placeholder},
                    )
                    .execution_options(synchronize_session=False)
                )
                session.execute(
                    update(challenge)
                    .where(challenge.registration_intent_id.in_(ids))
                    .values(
                        row_version=challenge.row_version + 1, **{column: placeholder}
                    )
                    .execution_options(synchronize_session=False)
                )
                removed += len(ids)
    return removed


def _tidy_cases_and_messages(session: Session, *, days: int) -> dict[str, int]:
    """Cancel lapsed recovery cases; drop the address from long-finished messages."""
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        cancelled = session.execute(
            update(AccountRecoveryCase)
            .where(
                AccountRecoveryCase.status.in_(("REQUESTED", "VERIFIED", "APPROVED")),
                AccountRecoveryCase.expires_at <= now,
            )
            .values(status="CANCELLED", row_version=AccountRecoveryCase.row_version + 1)
            .execution_options(synchronize_session=False)
        ).rowcount
        cleared = session.execute(
            update(TransactionalOutbox)
            .where(
                TransactionalOutbox.status.in_(("SENT", "FAILED", "EXPIRED")),
                TransactionalOutbox.updated_at <= now - timedelta(days=days),
                TransactionalOutbox.destination != _REMOVED,
            )
            .values(destination=_REMOVED, row_version=TransactionalOutbox.row_version + 1)
            .execution_options(synchronize_session=False)
        ).rowcount
    return {"account_recovery_case": int(cancelled or 0), "outbox_addresses_removed": int(cleared or 0)}


@authority_operation
def run_maintenance(session: Session, *, batch_size: int = 500) -> dict[str, int]:
    """One recorded maintenance run: expiry, then approved removal of abandoned details."""
    try:
        counts = expire_authentication_artifacts(session, batch_size=batch_size)
        counts["registration_details_removed"] = _remove_abandoned_registration_details(
            session, days=pii_retention_days(), batch_size=batch_size
        )
        counts.update(_tidy_cases_and_messages(session, days=pii_retention_days()))
    except Exception as error:
        record_auth_security_event(
            session,
            action_code=MAINTENANCE_ACTION,
            outcome=DENIED,
            reason_code=f"FAILED:{type(error).__name__}"[:40],
            category="MAINTENANCE",
        )
        raise
    record_auth_security_event(
        session,
        action_code=MAINTENANCE_ACTION,
        outcome=SUCCESS,
        reason_code=f"ROWS={sum(counts.values())}",
        category="MAINTENANCE",
    )
    return counts


def start_periodic_maintenance(session_factory, interval: int) -> threading.Event:
    """Run until the returned event is set. Failures are recorded and the next run retries."""
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(interval):
            try:
                with session_factory() as session:
                    run_maintenance(session)
            except Exception as error:  # noqa: BLE001
                logger.error("authentication maintenance failed: %s", type(error).__name__)

    threading.Thread(target=loop, name="auth-maintenance", daemon=True).start()
    return stop


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.authn.maintenance", description=__doc__)
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args(argv)
    from app.db.session import get_authority_session_factory
    from app.authn.config import load_rate_limiter_backend_from_env
    from app.authn.email_graph import GraphEmailDeliveryAdapter, load_graph_config
    from app.authn.outbox import drain
    from app.authn.outbox_worker import enqueue_security_alerts

    with get_authority_session_factory()() as session:
        counts = run_maintenance(session, batch_size=args.batch_size)
        config = load_graph_config()
        if config is not None:
            enqueue_security_alerts(session)
            # The same shared limits as the application; strict environments require them.
            adapter = GraphEmailDeliveryAdapter(config, limiter=load_rate_limiter_backend_from_env())
            counts.update(drain(session, email_adapter=adapter, sms_adapter=None))
    for table, count in counts.items():
        print(f"{table}: {count} processed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
