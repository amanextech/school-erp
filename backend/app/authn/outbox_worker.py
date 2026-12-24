"""AUTH-028 / AUTH-032: operator alert notification and the retry worker for the outbox."""

from __future__ import annotations

import logging
import threading
from functools import partial

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.repository import crossed_alerts
from app.authn.outbox import drain, enqueue
from app.authz.models import UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.platform.models import OWNER, SECURITY, PlatformOperator, PlatformRoleAssignment

logger = logging.getLogger("school_erp.outbox")


@authority_operation
def enqueue_security_alerts(session: Session) -> int:
    """AUTH-028 / AUTH-032: tell Platform Owners and Security operators, once an hour per alert.

    The email names no account and no count; the detail stays behind the authorized screen.
    """
    queued = 0
    with service_transaction(session):
        alerts = crossed_alerts(session)
        if not alerts:
            return 0
        now = session.scalar(select(UTC_NOW))
        recipients = session.execute(
            select(UserAccount.id, UserAccount.verified_email)
            .join(PlatformOperator, PlatformOperator.user_id == UserAccount.id)
            .join(PlatformRoleAssignment, PlatformRoleAssignment.operator_id == PlatformOperator.id)
            .where(
                PlatformOperator.status == "ACTIVE",
                PlatformRoleAssignment.status == "ACTIVE",
                PlatformRoleAssignment.role_code.in_((OWNER, SECURITY)),
                UserAccount.account_status == "ACTIVE",
                UserAccount.verified_email.is_not(None),
            )
            .distinct()
        ).all()
        for alert in alerts:
            for user_id, address in recipients:
                key = f"alert:{alert['alert']}:{alert['user_id'] or 0}:{now:%Y%m%d%H}:{user_id}"
                queued += enqueue(
                    session, kind="ALERT", channel="EMAIL", event="SECURITY_ALERT",
                    destination=address, user_id=user_id, dedupe_key=key[:120],
                ) is not None
    return queued


def start_worker(session_factory, adapters, interval: int = 60) -> threading.Event:
    """Retry and alert until the returned event is set. ``adapters`` gives ``(email, sms)``."""
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(interval):
            email_adapter, sms_adapter = adapters()
            # Separate steps: a failed alert pass must not hold back waiting notices.
            for step in (
                enqueue_security_alerts,
                partial(drain, email_adapter=email_adapter, sms_adapter=sms_adapter),
            ):
                try:
                    with session_factory() as session:
                        step(session)
                except Exception as error:  # noqa: BLE001 - the next pass retries
                    logger.error("outbox worker failed: %s", type(error).__name__)

    threading.Thread(target=loop, name="outbox-worker", daemon=True).start()
    return stop
