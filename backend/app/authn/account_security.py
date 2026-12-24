"""Shared account-security rules (AUTH-022 / AUTH-023 / AUTH-024).

One place for what every sensitive account operation needs: a live session re-read under
lock, the 15-minute reauthentication window on the database clock, ending sessions together
with their workspace tokens, invalidating credentials tied to a contact, and security
notices. Functions that change data run inside the caller's ``service_transaction``.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import socket
import uuid

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.audit.denials import record_auth_security_event
from app.audit.events import platform_event
from app.audit.models import DENIED, SUCCESS, PlatformAuditEvent
from app.authn import outbox
from app.authn.contracts import SecurityNoticeSender
from app.authn.models import (
    AccountRecoveryCase,
    AuthSession,
    ContactLinkChallenge,
    EmailOtpChallenge,
    MobileOtpChallenge,
    PasswordCredential,
    PasswordRecoveryToken,
)
from app.authz.models import UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, InvalidInput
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
        # AUTH-028: recorded here so no step-up caller can forget; written on its own
        # connection, so it survives the caller's rollback.
        record_auth_security_event(
            session,
            action_code="auth.step_up",
            outcome=DENIED,
            reason_code="REAUTHENTICATION_REQUIRED",
            actor_type="USER",
            actor_id=live.user_id,
            category="AUTH",
        )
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


logger = logging.getLogger("school_erp.authn")
REVOKE_ACCOUNT_ACTION = "auth_session.emergency_revoke_account"
REVOKE_ALL_ACTION = "auth_session.emergency_revoke_all"
_INCIDENT_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,79}\Z")


def _execution_identity() -> dict[str, str]:
    """The operating-system account of this process, taken from the OS itself.

    Not an argument or an environment variable, so a caller cannot simply type a name. It
    identifies a person only where each operator has their own host account.
    """
    if os.name == "nt":
        # Asked of Windows for this process's token: works without a console or an
        # interactive logon, and unlike the USERNAME variable a caller cannot set it.
        buffer = ctypes.create_unicode_buffer(257)
        size = ctypes.c_ulong(len(buffer))
        if not ctypes.windll.advapi32.GetUserNameW(buffer, ctypes.byref(size)):
            raise ctypes.WinError()
        user = buffer.value
    else:
        import pwd

        user = pwd.getpwuid(os.geteuid()).pw_name
    return {"os_user": user, "host": socket.gethostname()}


def record_revocation_attempt(
    session: Session,
    *,
    user_id: int | None,
    incident: str,
    outcome: str,
    counts: dict[str, int] | None = None,
) -> None:
    """Add the audit record of an emergency revocation (inside the caller's transaction)."""
    changes = {
        **_execution_identity(),
        "database_user": session.scalar(select(func.current_user())),
        "incident_reference": incident if _INCIDENT_REFERENCE.match(incident) else "INVALID",
        "scope": "PLATFORM" if user_id is None else "ACCOUNT",
        **(counts or {}),
    }
    session.add(
        PlatformAuditEvent(
            actor_type="SYSTEM",
            actor_id=None,
            organization_id=None,
            action_code=REVOKE_ALL_ACTION if user_id is None else REVOKE_ACCOUNT_ACTION,
            subject_kind="auth_session" if user_id is None else "user_account",
            subject_id=user_id or 0,
            outcome=outcome,
            changes_json=changes,
            correlation_id=str(uuid.uuid4()),
        )
    )


def _record_refused_revocation(session: Session, *, user_id: int | None, incident: str) -> None:
    """Record a refused or failed attempt. A malformed reference is stored as INVALID only."""
    try:
        with service_transaction(session):
            record_revocation_attempt(session, user_id=user_id, incident=incident, outcome=DENIED)
    except Exception as error:  # noqa: BLE001 - the original failure is what matters
        logger.error("a failed revocation could not be recorded: %s", type(error).__name__)


def _audited_revocation(session: Session, *, user_id: int | None, incident: str, work):
    """Revoke and record in one transaction; a failed attempt is recorded on its own."""
    if not _INCIDENT_REFERENCE.match(incident):
        _record_refused_revocation(session, user_id=user_id, incident=incident)
        raise InvalidInput("The incident reference must be 1 to 80 letters, digits or . _ / -")
    try:
        with service_transaction(session):
            counts = work(session.scalar(select(UTC_NOW)))
            record_revocation_attempt(
                session, user_id=user_id, incident=incident, outcome=SUCCESS, counts=counts
            )
    except Exception:
        _record_refused_revocation(session, user_id=user_id, incident=incident)
        raise
    return counts


@authority_operation
def revoke_account_sessions(session: Session, *, user_id: int, incident: str) -> dict[str, int]:
    """AUTH-028: end one account's sessions, workspace tokens and recovery links."""

    def work(now):
        return {
            "sessions_revoked": end_sessions(
                session, user_id=user_id, reason="INCIDENT_RESPONSE", now=now
            ),
            "recovery_links_superseded": supersede_recovery_tokens(session, user_id=user_id),
        }

    return _audited_revocation(session, user_id=user_id, incident=incident, work=work)


@authority_operation
def end_all_sessions(session: Session, *, incident: str) -> dict[str, int]:
    """AUTH-028: emergency revocation of every session, workspace token and recovery link."""

    def work(now):
        users = list(
            session.scalars(
                select(AuthSession.user_id).where(AuthSession.status == ACTIVE).distinct()
            )
        )
        sessions = sum(
            end_sessions(session, user_id=user_id, reason="INCIDENT_REVOKE_ALL", now=now)
            for user_id in users
        )
        pending = session.scalars(
            select(PasswordRecoveryToken.user_id)
            .where(PasswordRecoveryToken.status == "PENDING")
            .distinct()
        ).all()
        links = sum(supersede_recovery_tokens(session, user_id=user_id) for user_id in pending)
        return {
            "accounts": len(users),
            "sessions_revoked": sessions,
            "recovery_links_superseded": links,
        }

    return _audited_revocation(session, user_id=None, incident=incident, work=work)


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
    # An open assisted-recovery case is an outstanding recovery credential too.
    session.execute(
        update(AccountRecoveryCase)
        .where(
            AccountRecoveryCase.user_id == user_id,
            AccountRecoveryCase.status.in_(("REQUESTED", "VERIFIED", "APPROVED")),
        )
        .values(status="CANCELLED")
    )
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
    outbox_id: int | None = None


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
        outbox_id = outbox.enqueue(
            session,
            kind="SECURITY_NOTICE",
            channel=channel,
            event=event,
            destination=destination,
            user_id=account.id,
        )
        if notices is not None:
            notices.append(SecurityNotice(channel, account.id, event, destination, outbox_id))


@authority_operation
def dispatch_security_notices(
    session: Session,
    *,
    notices: list[SecurityNotice],
    email_adapter: object | None,
    sms_adapter: object | None,
) -> None:
    """Send committed notices now and audit the outcome; a drain retries what fails."""
    for notice in notices:
        outcome = outbox.deliver(
            session, notice.outbox_id, email_adapter=email_adapter, sms_adapter=sms_adapter
        )
        if outcome is None:  # already claimed or sent by a drain
            continue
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
