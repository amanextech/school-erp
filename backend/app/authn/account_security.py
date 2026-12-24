"""Shared account-security rules (AUTH-022 / AUTH-023 / AUTH-024).

One place for what every sensitive account operation needs: a live session re-read under
lock, the 15-minute reauthentication window on the database clock, ending sessions together
with their workspace tokens, invalidating credentials tied to a contact, and security
notices. Functions that change data run inside the caller's ``service_transaction``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.audit.events import platform_event
from app.authn.contracts import SecurityNoticeSender
from app.authn.models import (
    AuthSession,
    ContactLinkChallenge,
    EmailOtpChallenge,
    MobileOtpChallenge,
    PasswordCredential,
    PasswordRecoveryToken,
)
from app.authz.models import UserAccount
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied
from app.organizations.models import ACTIVE

REVOKED = "REVOKED"
REAUTH_WINDOW = timedelta(minutes=15)


def reauth_evidence_at(auth_session: AuthSession) -> datetime:
    """Latest persisted proof of a live credential check: login or explicit reauthentication."""
    evidence = auth_session.issued_at
    last = auth_session.last_reauthenticated_at
    if last is not None and last > evidence:
        evidence = last
    return evidence


def reauth_expires_at(auth_session: AuthSession) -> datetime:
    return reauth_evidence_at(auth_session) + REAUTH_WINDOW


def has_fresh_reauth(auth_session: AuthSession, now: datetime) -> bool:
    """True when credential proof (login, password or verified-contact OTP) is recent.

    ``now`` must come from the database clock. Persisted evidence only: a session whose
    latest proof is older than ``REAUTH_WINDOW`` never qualifies.
    """
    return reauth_expires_at(auth_session) > now


def has_independent_credential(session: Session, account: UserAccount) -> bool:
    """True when something other than the mobile number was established for this account."""
    if account.email_verified_at is not None:
        return True
    return (
        session.scalar(
            select(PasswordCredential.id).where(PasswordCredential.user_id == account.id).limit(1)
        )
        is not None
    )


def sign_in_is_proof(session: Session, auth_session: AuthSession) -> bool:
    """AUTH-022: an SMS sign-in is not recent proof for an account that has a stronger one,
    so whoever now holds a recycled number cannot go on to change the account."""
    if auth_session.auth_method != "MOBILE_OTP":
        return True
    account = session.get(UserAccount, auth_session.user_id)
    return account is not None and not has_independent_credential(session, account)


def require_live_session(session: Session, auth_session: AuthSession, *, now: datetime) -> AuthSession:
    """Lock and re-read the caller's session, so a just-revoked one changes nothing."""
    live = session.scalar(
        select(AuthSession)
        .where(AuthSession.id == auth_session.id, AuthSession.user_id == auth_session.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if live is None or live.status != ACTIVE or live.expires_at <= now:
        raise AccessDenied("Session is not active.", reason="SESSION_INACTIVE")
    return live


def require_fresh_reauth(session: Session, auth_session: AuthSession, *, now: datetime, message: str) -> AuthSession:
    live = require_live_session(session, auth_session, now=now)
    proved = live.last_reauthenticated_at is not None and live.last_reauthenticated_at + REAUTH_WINDOW > now
    if not (proved or (has_fresh_reauth(live, now) and sign_in_is_proof(session, live))):
        raise AccessDenied(message, reason="REAUTHENTICATION_REQUIRED")
    return live


def end_sessions(
    session: Session,
    *,
    user_id: int,
    reason: str,
    now: datetime,
    keep_session_id: int | None = None,
) -> int:
    """Revoke the account's active sessions and their workspace tokens (inside caller tx)."""
    from app.authz.workspaces import revoke_session_workspace_contexts

    query = select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.status == ACTIVE)
    if keep_session_id is not None:
        query = query.where(AuthSession.id != keep_session_id)
    rows = list(session.scalars(query.order_by(AuthSession.id).with_for_update()))
    for row in rows:
        row.status = REVOKED
        row.revoked_at = now
        row.revocation_reason = reason
        revoke_session_workspace_contexts(session, session_id=row.id)
    return len(rows)


def supersede_recovery_tokens(session: Session, *, user_id: int) -> int:
    rows = list(
        session.scalars(
            select(PasswordRecoveryToken)
            .where(
                PasswordRecoveryToken.user_id == user_id,
                PasswordRecoveryToken.status == "PENDING",
            )
            .with_for_update()
        )
    )
    for row in rows:
        row.status = "SUPERSEDED"
    return len(rows)


def supersede_contact_challenges(session: Session, *, user_id: int, channel: str, target: str) -> None:
    """Kill every outstanding code of this account tied to a contact it is giving up."""
    model = EmailOtpChallenge if channel == "EMAIL" else MobileOtpChallenge
    column = EmailOtpChallenge.email if channel == "EMAIL" else MobileOtpChallenge.mobile_number
    session.execute(
        update(model)
        .where(model.user_id == user_id, column == target, model.status == "PENDING")
        .values(status="SUPERSEDED")
    )
    session.execute(
        update(ContactLinkChallenge)
        .where(
            ContactLinkChallenge.user_id == user_id,
            ContactLinkChallenge.channel == channel,
            ContactLinkChallenge.status == "PENDING",
        )
        .values(status="SUPERSEDED")
    )


# --- Security notices ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SecurityNotice:
    """One notice owed to one contact. Carries an event code only, never a secret."""

    channel: str  # "EMAIL" | "SMS"
    user_id: int
    event: str
    destination: str = field(repr=False)


def verified_destinations(account: UserAccount) -> list[tuple[str, str]]:
    """Contacts currently verified on the account (read from the base columns)."""
    found: list[tuple[str, str]] = []
    if account.email_verified_at is not None and account.login_email:
        found.append(("EMAIL", account.login_email))
    if account.mobile_verified_at is not None and account.mobile_number:
        found.append(("SMS", account.mobile_number))
    return found


def queue_notices(
    session: Session,
    account: UserAccount,
    event: str,
    destinations: Iterable[tuple[str, str]],
    notices: list[SecurityNotice] | None,
) -> None:
    """Audit each generated notice with the change; the caller sends them after commit."""
    for channel, destination in dict.fromkeys(destinations):
        platform_event(
            session,
            None,
            "security_notification.generated",
            account,
            changes={"notice": event, "channel": channel},
        )
        if notices is not None:
            notices.append(SecurityNotice(channel, account.id, event, destination))


@authority_operation
def dispatch_security_notices(
    session: Session,
    *,
    notices: list[SecurityNotice],
    email_adapter: object | None,
    sms_adapter: object | None,
) -> None:
    """Hand committed notices to a capable adapter and audit the outcome. Never raises."""
    for notice in notices:
        adapter = email_adapter if notice.channel == "EMAIL" else sms_adapter
        outcome = "NOT_CONFIGURED"
        if isinstance(adapter, SecurityNoticeSender):
            try:
                outcome = adapter.send_security_notice(
                    destination=notice.destination, notice=notice.event
                ).status
            except Exception:  # noqa: BLE001 - the change already committed
                outcome = "EXCEPTION"
        with service_transaction(session):
            account = session.get(UserAccount, notice.user_id)
            if account is not None:
                platform_event(
                    session,
                    None,
                    "security_notification.sent" if outcome == "SENT" else "security_notification.not_sent",
                    account,
                    changes={"notice": notice.event, "channel": notice.channel, "outcome": outcome},
                )
