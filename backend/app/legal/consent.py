"""Purpose-specific consent: grant, status, history, withdrawal, re-grant (PRIVACY-001 §10).

* Consent is only ever recorded from an explicit request by the account holder; there
  is no preselection and nothing is inferred from silence or inactivity.
* Every grant names the purpose and the exact notice version shown. Acknowledging a
  notice or accepting the Terms is not consent.
* History is append-only. Withdrawal adds a record; it deletes nothing.
* Purposes processed on another basis (``LEGITIMATE_USE``, ``REVIEW_REQUIRED`` without
  a consent requirement) are not offered here, so that basis stays distinguishable.

**Effect of withdrawal.** ``consent_is_active`` is the single check a future processing
service must make before processing for a consent-based purpose. No current service
performs consent-based processing (the seeded purposes do not require consent), so
none consumes it yet; nothing here claims that existing processing stops.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import platform_event
from app.authz.models import UserAccount
from app.db.transaction import authority_operation, service_transaction
from app.errors import Conflict, InvalidInput, LegalRequirement, NotFound
from app.legal.documents import current_version
from app.legal.models import (
    EXTERNAL_PROVIDER,
    GRANTED,
    PLATFORM_ACCOUNT,
    PUBLISHED,
    WITHDRAWN,
    ConsentRecord,
    LegalDocumentVersion,
    ProcessingPurpose,
)

# Self-service consent is offered for these contexts. Institutional consent (the
# institution as Data Fiduciary) needs the institution's own notice and is future work.
SELF_SERVICE_CONTEXTS = (PLATFORM_ACCOUNT, EXTERNAL_PROVIDER)
NOT_GIVEN = "NOT_GIVEN"


@dataclass(frozen=True, slots=True)
class ConsentState:
    purpose: ProcessingPurpose
    status: str  # GRANTED, WITHDRAWN or NOT_GIVEN
    notice_version_id: int | None
    changed_at: datetime | None
    current_notice: LegalDocumentVersion | None

    @property
    def notice_updated(self) -> bool:
        """Granted under an earlier notice than the one now in effect."""
        return (
            self.status == GRANTED
            and self.current_notice is not None
            and self.notice_version_id != self.current_notice.id
        )


def _purposes(session: Session) -> list[ProcessingPurpose]:
    return list(
        session.scalars(
            select(ProcessingPurpose)
            .where(
                ProcessingPurpose.consent_required.is_(True),
                ProcessingPurpose.status == "ACTIVE",
                ProcessingPurpose.processing_context.in_(SELF_SERVICE_CONTEXTS),
            )
            .order_by(ProcessingPurpose.id)
        )
    )


def _purpose(session: Session, code: object) -> ProcessingPurpose:
    if not isinstance(code, str) or not code:
        raise InvalidInput("purpose_code is required.")
    purpose = session.scalar(select(ProcessingPurpose).where(ProcessingPurpose.purpose_code == code))
    if purpose is None or purpose.status != "ACTIVE":
        raise NotFound("Processing purpose not found.")
    if not purpose.consent_required:
        raise Conflict("This purpose is not based on consent.")
    if purpose.processing_context not in SELF_SERVICE_CONTEXTS:
        raise Conflict("Consent for institutional processing is not available yet.")
    return purpose


def _latest(session: Session, user_id: int, purpose_id: int) -> ConsentRecord | None:
    return session.scalar(
        select(ConsentRecord)
        .where(ConsentRecord.user_id == user_id, ConsentRecord.purpose_id == purpose_id)
        .order_by(ConsentRecord.id.desc())
        .limit(1)
    )


def _state(session: Session, user_id: int, purpose: ProcessingPurpose) -> ConsentState:
    last = _latest(session, user_id, purpose.id)
    return ConsentState(
        purpose=purpose,
        status=NOT_GIVEN if last is None else last.event_type,
        notice_version_id=None if last is None else last.notice_version_id,
        changed_at=None if last is None else last.occurred_at,
        current_notice=current_version(session, purpose.notice_document_id),
    )


def consent_is_active(session: Session, user_id: int, purpose_code: str) -> bool:
    """Whether processing for a consent-based purpose may proceed for this account."""
    purpose = session.scalar(
        select(ProcessingPurpose).where(ProcessingPurpose.purpose_code == purpose_code)
    )
    if purpose is None or purpose.status != "ACTIVE" or not purpose.consent_required:
        return False
    last = _latest(session, user_id, purpose.id)
    return last is not None and last.event_type == GRANTED


def statuses(session: Session, user_id: int) -> list[ConsentState]:
    with session.begin():
        return [_state(session, user_id, p) for p in _purposes(session)]


def history(session: Session, user_id: int) -> list[tuple[ConsentRecord, str]]:
    with session.begin():
        return [
            (row[0], row[1])
            for row in session.execute(
                select(ConsentRecord, ProcessingPurpose.purpose_code)
                .join(ProcessingPurpose, ProcessingPurpose.id == ConsentRecord.purpose_id)
                .where(ConsentRecord.user_id == user_id)
                .order_by(ConsentRecord.id.desc())
            )
        ]


def _lock_account(session: Session, user_id: int) -> None:
    session.execute(select(UserAccount.id).where(UserAccount.id == user_id).with_for_update())


def _add(
    session: Session, user_id: int, purpose: ProcessingPurpose, notice_id: int, event: str,
    correlation_id: str,
) -> None:
    session.add(
        ConsentRecord(
            user_id=user_id,
            purpose_id=purpose.id,
            notice_version_id=notice_id,
            event_type=event,
            context="ACCOUNT",
            correlation_id=correlation_id,
        )
    )
    session.flush()
    platform_event(
        session,
        None,
        f"consent.{event.lower()}",
        session.get(UserAccount, user_id),
        changes={"purpose_code": purpose.purpose_code, "notice_version_id": notice_id},
        correlation_id=correlation_id,
    )


@authority_operation
def grant(
    session: Session,
    user_id: int,
    *,
    purpose_code: str,
    notice_version_id: int,
    correlation_id: str | None = None,
) -> ConsentState:
    """Grant (or re-grant) consent under the notice version currently in effect.

    Idempotent: granting again under the same notice adds nothing.
    """
    if not isinstance(notice_version_id, int) or isinstance(notice_version_id, bool):
        raise InvalidInput("notice_version_id must be an integer.")
    correlation_id = correlation_id or str(uuid.uuid4())
    with service_transaction(session):
        _lock_account(session, user_id)
        purpose = _purpose(session, purpose_code)
        if current_version(session, purpose.notice_document_id) is None:
            raise LegalRequirement(
                "The notice for this purpose is not published.", reason="LEGAL_PUBLICATION_PENDING"
            )
        notice = session.get(LegalDocumentVersion, notice_version_id)
        if (
            notice is None
            or notice.status != PUBLISHED
            or notice.document_id != purpose.notice_document_id
        ):
            raise LegalRequirement("Unknown notice version.", reason="LEGAL_VERSION_INVALID")
        current = current_version(session, purpose.notice_document_id, notice.language)
        if current is None or notice.id != current.id:
            raise LegalRequirement(
                "The notice has a newer version; reload it.", reason="LEGAL_VERSION_OUTDATED"
            )
        last = _latest(session, user_id, purpose.id)
        if not (last is not None and last.event_type == GRANTED and last.notice_version_id == notice.id):
            _add(session, user_id, purpose, notice.id, GRANTED, correlation_id)
        state = _state(session, user_id, purpose)
    return state


@authority_operation
def withdraw(
    session: Session, user_id: int, *, purpose_code: str, correlation_id: str | None = None
) -> ConsentState:
    """Withdraw consent. Idempotent; when nothing is granted, nothing is recorded."""
    correlation_id = correlation_id or str(uuid.uuid4())
    with service_transaction(session):
        _lock_account(session, user_id)
        purpose = _purpose(session, purpose_code)
        last = _latest(session, user_id, purpose.id)
        if last is not None and last.event_type == GRANTED:
            _add(session, user_id, purpose, last.notice_version_id, WITHDRAWN, correlation_id)
        state = _state(session, user_id, purpose)
    return state
