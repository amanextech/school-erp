"""AUTH-032: transactional outbox for messages that carry no code, link or password.

A row is written in the same transaction as the change it reports, then claimed, sent and
marked. A restart between commit and send leaves a row that the next drain picks up.
Delivery is **at least once**: after a timeout or a process death during a send, nothing can
say whether the provider accepted the message, so it is sent again. ``SENT`` means the
provider accepted it, never that the recipient received it.

One-time codes and reset or activation links are deliberately NOT stored here: keeping a
usable credential at rest is the larger risk. Losing one costs the user a new request.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.authn.contracts import SecurityNoticeSender
from app.authn.models import TransactionalOutbox, UserInvitation
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction

MAX_ATTEMPTS = 5
BACKOFF_MINUTES = (1, 5, 15, 60)
LEASE = timedelta(minutes=2)
MESSAGE_TTL = timedelta(hours=24)


def enqueue(
    session: Session,
    *,
    kind: str,
    channel: str,
    event: str,
    destination: str,
    user_id: int | None = None,
    expires_at: datetime | None = None,
    dedupe_key: str | None = None,
) -> int | None:
    """Record a message inside the caller's transaction; ``None`` when already recorded."""
    if dedupe_key is not None and session.scalar(
        select(TransactionalOutbox.id).where(TransactionalOutbox.dedupe_key == dedupe_key)
    ):
        return None
    now = session.scalar(select(UTC_NOW))
    row = TransactionalOutbox(
        kind=kind,
        channel=channel,
        event=event,
        destination=destination,
        user_id=user_id,
        status="PENDING",
        attempts=0,
        next_attempt_at=now,
        expires_at=expires_at or now + MESSAGE_TTL,
        dedupe_key=dedupe_key,
    )
    session.add(row)
    session.flush()
    return row.id


def _stale_invitation(session: Session, row: TransactionalOutbox) -> bool:
    """A revoked or accepted invitation must not be announced."""
    if row.kind != "INVITATION" or not row.dedupe_key:
        return False
    invitation_id = int(row.dedupe_key.split(":")[1])
    status = session.scalar(
        select(UserInvitation.status).where(UserInvitation.id == invitation_id)
    )
    return status != "PENDING"


@authority_operation
def deliver(
    session: Session,
    outbox_id: int,
    *,
    email_adapter: object | None,
    sms_adapter: object | None,
) -> str | None:
    """Claim, send and record one row. ``None`` when it was not due or is owned elsewhere."""
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        row = session.scalar(
            select(TransactionalOutbox)
            .where(TransactionalOutbox.id == outbox_id)
            .with_for_update(skip_locked=True)
        )
        if (
            row is None
            or row.status not in ("PENDING", "SENDING")
            or row.next_attempt_at > now
        ):
            return None
        if row.expires_at <= now or _stale_invitation(session, row):
            row.status = "EXPIRED"
            return None
        if row.attempts >= MAX_ATTEMPTS:
            row.status = "FAILED"
            return None
        row.status = "SENDING"
        row.attempts += 1
        row.next_attempt_at = now + LEASE
        channel, destination, event, attempts = row.channel, row.destination, row.event, row.attempts

    adapter = email_adapter if channel == "EMAIL" else sms_adapter
    outcome = "NOT_CONFIGURED"
    if isinstance(adapter, SecurityNoticeSender):
        try:
            outcome = adapter.send_security_notice(destination=destination, notice=event).status
        except Exception:  # noqa: BLE001 - the change already committed
            outcome = "EXCEPTION"

    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        row = session.get(TransactionalOutbox, outbox_id, with_for_update=True)
        row.last_outcome = outcome
        if outcome == "SENT":
            row.status = "SENT"
        elif outcome == "REJECTED" or attempts >= MAX_ATTEMPTS:
            row.status = "FAILED"
        else:
            row.status = "PENDING"
            row.next_attempt_at = now + timedelta(
                minutes=BACKOFF_MINUTES[min(attempts, len(BACKOFF_MINUTES)) - 1]
            )
    return outcome


@authority_operation
def drain(
    session: Session,
    *,
    email_adapter: object | None,
    sms_adapter: object | None,
    limit: int = 50,
) -> dict[str, int]:
    """Send what is due, including rows abandoned by a stopped process."""
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        ids = list(
            session.scalars(
                select(TransactionalOutbox.id)
                .where(
                    TransactionalOutbox.status.in_(("PENDING", "SENDING")),
                    TransactionalOutbox.next_attempt_at <= now,
                )
                .order_by(TransactionalOutbox.id)
                .limit(limit)
            )
        )
    counts = {"sent": 0, "not_sent": 0}
    for outbox_id in ids:
        outcome = deliver(
            session, outbox_id, email_adapter=email_adapter, sms_adapter=sms_adapter
        )
        if outcome is not None:
            counts["sent" if outcome == "SENT" else "not_sent"] += 1
    return counts


def recent_invitation_notices(session: Session, invitation_id: int, since: datetime) -> tuple[int, int]:
    """``(all notices, notices since)`` for one invitation, for the resend limit."""
    prefix = f"invitation:{invitation_id}:"
    where = TransactionalOutbox.dedupe_key.like(prefix + "%")
    total = session.scalar(select(func.count(TransactionalOutbox.id)).where(where))
    recent = session.scalar(
        select(func.count(TransactionalOutbox.id)).where(
            and_(where, TransactionalOutbox.created_at > since)
        )
    )
    return int(total or 0), int(recent or 0)


def enqueue_invitation(session: Session, invitation: UserInvitation, sequence: int = 0) -> int | None:
    """Tell the invited address or number to activate or sign in. Carries no token."""
    return enqueue(
        session,
        kind="INVITATION",
        channel="SMS" if invitation.invited_mobile else "EMAIL",
        event="INVITATION",
        destination=invitation.invited_mobile or invitation.invited_email,
        expires_at=invitation.expires_at,
        dedupe_key=f"invitation:{invitation.id}:{sequence}",
    )
