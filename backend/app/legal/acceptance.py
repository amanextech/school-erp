"""Policy acknowledgement and acceptance evidence (LEGAL-001 §8, §9).

Separate, explicit events, never a single "accepted privacy" flag:

* the Privacy Policy and the Personal Data Collection Notice are **acknowledged**
  (the person was shown them; this is not consent to anything);
* the Terms of Service are **accepted** (accepting them is not consent to processing).

Consent for a purpose is a different record altogether (``app.legal.consent``).

Each record names the exact version, the action, the server time and the request's
correlation id, and nothing else: no headers, address, credential or bot-check token.
A retried request adds nothing (one record per account, version and action). Existing
accounts receive no back-dated records; they are asked to act instead
(``account_status``).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import platform_event
from app.authz.models import UserAccount
from app.db.transaction import authority_operation, service_transaction
from app.errors import InvalidInput, LegalRequirement
from app.legal import activation
from app.legal.documents import current_version
from app.legal.models import (
    ACCEPTED,
    ACKNOWLEDGED,
    DATA_COLLECTION_NOTICE,
    PRIVACY_POLICY,
    PUBLIC,
    PUBLISHED,
    TERMS_OF_SERVICE,
    LegalDocument,
    LegalDocumentVersion,
    PolicyAcceptance,
)

# What a new account must do, in the order it is shown.
REGISTRATION_REQUIREMENTS: tuple[tuple[str, str], ...] = (
    (DATA_COLLECTION_NOTICE, ACKNOWLEDGED),
    (PRIVACY_POLICY, ACKNOWLEDGED),
    (TERMS_OF_SERVICE, ACCEPTED),
)
_REQUIRED_ACTION = dict(REGISTRATION_REQUIREMENTS)
MAX_ITEMS = 10


@dataclass(frozen=True, slots=True)
class Requirement:
    document_code: str
    action: str
    version: LegalDocumentVersion | None


def _documents(session: Session) -> dict[str, LegalDocument]:
    codes = [code for code, _ in REGISTRATION_REQUIREMENTS]
    return {
        d.document_code: d
        for d in session.scalars(select(LegalDocument).where(LegalDocument.document_code.in_(codes)))
    }


def requirements(session: Session, language: str = "en") -> list[Requirement]:
    """The current version of each required document, preferring ``language``."""
    documents = _documents(session)
    result = []
    for code, action in REGISTRATION_REQUIREMENTS:
        document = documents.get(code)
        version = None
        if document is not None:
            version = current_version(session, document.id, language) or current_version(
                session, document.id
            )
        result.append(Requirement(code, action, version))
    return result


def registration_requirements(session: Session, language: str = "en") -> dict[str, Any]:
    with session.begin():
        items = requirements(session, language)
    published = all(item.version is not None for item in items)
    return {
        "activation_state": activation.activation_state(published=published),
        "enforced": activation.enforced(),
        "publication_complete": published,
        "frontend_integrated": activation.frontend_integrated(),
        "requirements": items,
    }


def _parse(items: object) -> list[tuple[int, str]]:
    if items is None:
        return []
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)) or len(items) > MAX_ITEMS:
        raise LegalRequirement("legal_acceptances must be a short list.", reason="LEGAL_VERSION_INVALID")
    pairs: list[tuple[int, str]] = []
    for item in items:
        if isinstance(item, Mapping):
            version_id, action = item.get("document_version_id"), item.get("action")
        else:
            version_id = getattr(item, "document_version_id", None)
            action = getattr(item, "action", None)
        if (
            not isinstance(version_id, int)
            or isinstance(version_id, bool)
            or version_id < 1
            or action not in (ACKNOWLEDGED, ACCEPTED)
        ):
            raise LegalRequirement(
                "Each acceptance needs a document_version_id and an action.",
                reason="LEGAL_VERSION_INVALID",
            )
        if (version_id, action) not in pairs:
            pairs.append((version_id, action))
    return pairs


def check(session: Session, items: object, *, require_all: bool) -> list[tuple[int, str]]:
    """Validate submitted acknowledgements inside the caller's transaction.

    Every item must name the version **currently in effect** of a public, required
    document, with that document's action. ``require_all`` additionally demands every
    requirement; if a required document has nothing published the request fails closed.
    """
    pairs = _parse(items)
    covered: set[str] = set()
    for version_id, action in pairs:
        row = session.execute(
            select(LegalDocumentVersion, LegalDocument.document_code, LegalDocument.audience)
            .join(LegalDocument, LegalDocument.id == LegalDocumentVersion.document_id)
            .where(LegalDocumentVersion.id == version_id)
        ).one_or_none()
        if row is None or row[0].status != PUBLISHED or row[2] != PUBLIC:
            raise LegalRequirement("Unknown legal document version.", reason="LEGAL_VERSION_INVALID")
        version, code, _ = row
        if _REQUIRED_ACTION.get(code) != action:
            raise LegalRequirement(
                f"{code} cannot be {action.lower()} here.", reason="LEGAL_VERSION_INVALID"
            )
        current = current_version(session, version.document_id, version.language)
        if current is None or current.id != version.id:
            raise LegalRequirement(
                f"{code} has a newer version; reload it.", reason="LEGAL_VERSION_OUTDATED"
            )
        covered.add(code)
    if require_all:
        items_now = requirements(session)
        if any(item.version is None for item in items_now):
            raise LegalRequirement(
                "Registration is unavailable until the legal documents are published.",
                reason="LEGAL_PUBLICATION_PENDING",
            )
        missing = [item.document_code for item in items_now if item.document_code not in covered]
        if missing:
            raise LegalRequirement(
                "Please review and confirm: " + ", ".join(missing) + ".",
                reason="LEGAL_ACCEPTANCE_REQUIRED",
            )
    return pairs


def check_for_registration(session: Session, items: object) -> list[tuple[int, str]]:
    """``check`` with the environment's enforcement setting."""
    return check(session, items, require_all=activation.enforced())


def record(
    session: Session,
    user_id: int,
    pairs: Iterable[Sequence[Any]],
    *,
    context: str,
    correlation_id: str | None = None,
) -> list[PolicyAcceptance]:
    """Insert the records inside the caller's transaction, skipping any already held."""
    correlation_id = correlation_id or str(uuid.uuid4())
    added = []
    for version_id, action in pairs:
        exists = session.scalar(
            select(PolicyAcceptance.id).where(
                PolicyAcceptance.user_id == user_id,
                PolicyAcceptance.document_version_id == version_id,
                PolicyAcceptance.action == action,
            )
        )
        if exists is not None:
            continue
        row = PolicyAcceptance(
            user_id=user_id,
            document_version_id=version_id,
            action=action,
            context=context,
            correlation_id=correlation_id,
        )
        session.add(row)
        added.append(row)
    if added:
        session.flush()
        account = session.get(UserAccount, user_id)
        platform_event(
            session,
            None,
            "legal.acceptance_recorded",
            account,
            changes={
                "versions": [[r.document_version_id, r.action] for r in added],
                "context": context,
            },
            correlation_id=correlation_id,
        )
    return added


def for_intent(pairs: Sequence[tuple[int, str]]) -> list[dict[str, Any]] | None:
    """The form stored on a registration intent until the account exists."""
    if not pairs:
        return None
    return [{"document_version_id": v, "action": a} for v, a in pairs]


def from_intent(stored: object) -> list[tuple[int, str]]:
    if not stored:
        return []
    if not isinstance(stored, list):
        raise InvalidInput("Stored legal acknowledgements are malformed.")
    return [(int(item["document_version_id"]), str(item["action"])) for item in stored]


# --- Existing accounts ----------------------------------------------------------------


def account_status(session: Session, user_id: int, language: str = "en") -> dict[str, Any]:
    """What this account has acknowledged, and what it must still do.

    Action is required for a current version not yet acknowledged/accepted when the
    account never confirmed that document at all, or the new version is marked as a
    material change. Nothing here blocks sign-out, legal pages or data-rights requests.
    """
    with session.begin():
        items = requirements(session, language)
        held = session.execute(
            select(
                PolicyAcceptance.document_version_id,
                PolicyAcceptance.action,
                PolicyAcceptance.occurred_at,
                LegalDocument.document_code,
            )
            .join(LegalDocumentVersion, LegalDocumentVersion.id == PolicyAcceptance.document_version_id)
            .join(LegalDocument, LegalDocument.id == LegalDocumentVersion.document_id)
            .where(PolicyAcceptance.user_id == user_id)
            .order_by(PolicyAcceptance.id)
        ).all()
    documents = []
    for item in items:
        mine = [h for h in held if h.document_code == item.document_code and h.action == item.action]
        last = mine[-1] if mine else None
        current_done = item.version is not None and any(
            h.document_version_id == item.version.id for h in mine
        )
        reason = None
        if item.version is not None and not current_done:
            if last is None:
                reason = "NOT_YET_CONFIRMED"
            elif item.version.material_change:
                reason = "MATERIAL_CHANGE"
        documents.append(
            {
                "document_code": item.document_code,
                "action": item.action,
                "current_version": item.version,
                "confirmed_current": current_done,
                "last_confirmed_version_id": None if last is None else last.document_version_id,
                "last_confirmed_at": None if last is None else last.occurred_at,
                "action_required": reason is not None,
                "reason": reason,
            }
        )
    return {
        "enforced": activation.enforced(),
        "action_required": any(d["action_required"] for d in documents),
        "documents": documents,
    }


@authority_operation
def confirm(
    session: Session, user_id: int, items: object, *, correlation_id: str | None = None
) -> list[PolicyAcceptance]:
    """An existing account acknowledges/accepts current versions. Idempotent."""
    with service_transaction(session):
        pairs = check(session, items, require_all=False)
        if not pairs:
            raise LegalRequirement("Nothing to confirm.", reason="LEGAL_VERSION_INVALID")
        session.execute(
            select(UserAccount.id).where(UserAccount.id == user_id).with_for_update()
        )
        return record(session, user_id, pairs, context="ACCOUNT", correlation_id=correlation_id)
