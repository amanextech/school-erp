"""Versioned legal documents: public reads, drafting and publication (LEGAL-001).

* Content is plain text or a Markdown subset. Anything that could execute in a browser
  (HTML tags, ``javascript:``/``vbscript:``/``data:`` links) is refused on input, and
  clients render it as text, never as raw HTML.
* Drafting (``PLATFORM_LEGAL_EDITOR``) and publishing (``PLATFORM_LEGAL_PUBLISHER``)
  are separate delegated roles, held only when given explicitly. An ACTIVE
  ``PLATFORM_OWNER`` holds both authorities itself (Product Owner decision,
  GROUP-B-LEGAL-AND-UX-001, 11 December 2026), always checked against the stored role
  assignment. No other operator, and no tenant user, can see a draft.
* A published version is never changed. Title, content and hash cannot be updated by
  any application identity at all; a correction is a new version.
* Only ``PUBLIC`` documents are ever served publicly, and only published versions
  whose effective time has arrived (or a specific published version by id).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import platform_event
from app.authz.context import PlatformContext
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.legal.models import (
    DISCARDED,
    DOCUMENTS,
    DRAFT,
    PUBLIC,
    PUBLISHED,
    LegalDocument,
    LegalDocumentVersion,
)
from app.platform.models import LEGAL_EDITOR, LEGAL_PUBLISHER, OWNER

# Who may do what. The Platform Owner is included in every set; the delegated roles keep
# their separation of duties (an editor does not publish, a publisher does not draft).
_READ_LEGAL = (OWNER, LEGAL_EDITOR, LEGAL_PUBLISHER)
_DRAFT_LEGAL = (OWNER, LEGAL_EDITOR)
_PUBLISH_LEGAL = (OWNER, LEGAL_PUBLISHER)
from app.platform.service import require_platform_role
from app.validation import instant_value

MAX_CONTENT = 200_000
_LANGUAGE = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?$")
_LABEL = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.\-]{0,19}$")
# Any tag-like construct, HTML comment, processing instruction or doctype.
# Tags, closing tags, comments, declarations and processing instructions.
_HTML = re.compile(r"<\s*(?:[!?]|/?\s*[A-Za-z])")
_UNSAFE_SCHEME = re.compile(r"(javascript|vbscript|data)\s*:", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def normalize_content(value: object) -> str:
    """Plain text / Markdown subset with ``\\n`` line endings, or ``InvalidInput``."""
    if not isinstance(value, str):
        raise InvalidInput("content must be text.")
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise InvalidInput("content is required.")
    if len(text) > MAX_CONTENT:
        raise InvalidInput(f"content is limited to {MAX_CONTENT} characters.")
    if _CONTROL.search(text):
        raise InvalidInput("content contains control characters.")
    if _HTML.search(text):
        raise InvalidInput("content must not contain HTML; use plain text or Markdown.")
    if _UNSAFE_SCHEME.search(text):
        raise InvalidInput("content must not contain javascript:, vbscript: or data: links.")
    return text


def content_hash(text: str) -> str:
    """SHA-256 of the normalized content's UTF-8 bytes: what a client can recompute."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _title(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 200:
        raise InvalidInput("title is required (at most 200 characters).")
    title = value.strip()
    if _CONTROL.search(title) or "<" in title or ">" in title:
        raise InvalidInput("title must be plain text.")
    return title


def language_value(value: object) -> str:
    if not isinstance(value, str) or not _LANGUAGE.match(value):
        raise InvalidInput("language must be a language tag such as 'en' or 'hi-IN'.")
    return value


def _label(value: object) -> str:
    if not isinstance(value, str) or not _LABEL.match(value):
        raise InvalidInput("version_label must be 1-20 letters, digits, dots or hyphens.")
    return value


def document_by_code(session: Session, code: str) -> LegalDocument:
    if code not in DOCUMENTS:
        raise NotFound("Legal document not found.")
    document = session.scalar(select(LegalDocument).where(LegalDocument.document_code == code))
    if document is None:
        raise NotFound("Legal document not found.")
    return document


# --- Reads ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class VersionView:
    version: LegalDocumentVersion
    document_code: str
    audience: str


def current_version(
    session: Session, document_id: int, language: str | None = None
) -> LegalDocumentVersion | None:
    """The published version in effect now (for one language, or the newest of any)."""
    query = select(LegalDocumentVersion).where(
        LegalDocumentVersion.document_id == document_id,
        LegalDocumentVersion.status == PUBLISHED,
        LegalDocumentVersion.effective_from <= UTC_NOW,
    )
    if language is not None:
        query = query.where(LegalDocumentVersion.language == language)
    return session.scalar(
        query.order_by(
            LegalDocumentVersion.effective_from.desc(), LegalDocumentVersion.id.desc()
        ).limit(1)
    )


def is_current(session: Session, version: LegalDocumentVersion) -> bool:
    current = current_version(session, version.document_id, version.language)
    return current is not None and current.id == version.id


def public_documents(session: Session) -> list[tuple[LegalDocument, list[LegalDocumentVersion]]]:
    """Each public document with its current version per language (none if unpublished)."""
    with session.begin():
        documents = list(
            session.scalars(
                select(LegalDocument)
                .where(LegalDocument.audience == PUBLIC)
                .order_by(LegalDocument.id)
            )
        )
        result = []
        for document in documents:
            languages = session.scalars(
                select(LegalDocumentVersion.language)
                .where(
                    LegalDocumentVersion.document_id == document.id,
                    LegalDocumentVersion.status == PUBLISHED,
                    LegalDocumentVersion.effective_from <= UTC_NOW,
                )
                .distinct()
                .order_by(LegalDocumentVersion.language)
            )
            current = [current_version(session, document.id, lang) for lang in languages]
            result.append((document, [v for v in current if v is not None]))
    return result


def public_current(session: Session, code: str, language: str) -> LegalDocumentVersion:
    language = language_value(language)
    with session.begin():
        document = document_by_code(session, code)
        if document.audience != PUBLIC:
            raise NotFound("Legal document not found.")
        version = current_version(session, document.id, language)
        if version is None:
            raise NotFound("No published version is in effect.")
    return version


def public_history(session: Session, code: str) -> list[LegalDocumentVersion]:
    """Published versions that have taken effect, newest first (metadata for history)."""
    with session.begin():
        document = document_by_code(session, code)
        if document.audience != PUBLIC:
            raise NotFound("Legal document not found.")
        return list(
            session.scalars(
                select(LegalDocumentVersion)
                .where(
                    LegalDocumentVersion.document_id == document.id,
                    LegalDocumentVersion.status == PUBLISHED,
                    LegalDocumentVersion.effective_from <= UTC_NOW,
                )
                .order_by(
                    LegalDocumentVersion.effective_from.desc(), LegalDocumentVersion.id.desc()
                )
            )
        )


def public_version(session: Session, version_id: int) -> VersionView:
    """One published version of a public document: current, historical or scheduled."""
    with session.begin():
        row = session.execute(
            select(LegalDocumentVersion, LegalDocument.document_code, LegalDocument.audience)
            .join(LegalDocument, LegalDocument.id == LegalDocumentVersion.document_id)
            .where(LegalDocumentVersion.id == version_id)
        ).one_or_none()
    if row is None or row[0].status != PUBLISHED or row[2] != PUBLIC:
        raise NotFound("Legal document version not found.")
    return VersionView(*row)


# --- Administration (platform roles) ------------------------------------------------


def _platform(context: object) -> PlatformContext:
    if type(context) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    return context


def admin_documents(
    session: Session, context: PlatformContext
) -> list[tuple[LegalDocument, list[LegalDocumentVersion]]]:
    """Every document, internal ones included, with every version (drafts included)."""
    with session.begin():
        require_platform_role(session, _platform(context), *_READ_LEGAL)
        documents = list(session.scalars(select(LegalDocument).order_by(LegalDocument.id)))
        versions = list(
            session.scalars(select(LegalDocumentVersion).order_by(LegalDocumentVersion.id))
        )
    by_document: dict[int, list[LegalDocumentVersion]] = {}
    for version in versions:
        by_document.setdefault(version.document_id, []).append(version)
    return [(d, by_document.get(d.id, [])) for d in documents]


def admin_version(session: Session, context: PlatformContext, version_id: int) -> VersionView:
    with session.begin():
        require_platform_role(session, _platform(context), *_READ_LEGAL)
        row = session.execute(
            select(LegalDocumentVersion, LegalDocument.document_code, LegalDocument.audience)
            .join(LegalDocument, LegalDocument.id == LegalDocumentVersion.document_id)
            .where(LegalDocumentVersion.id == version_id)
        ).one_or_none()
    if row is None:
        raise NotFound("Legal document version not found.")
    return VersionView(*row)


@authority_operation
def create_draft(
    session: Session,
    context: PlatformContext,
    *,
    document_code: str,
    version_label: str,
    language: str,
    title: str,
    content: str,
    material_change: bool = False,
) -> LegalDocumentVersion:
    _platform(context)
    label = _label(version_label)
    lang = language_value(language)
    clean_title = _title(title)
    text = normalize_content(content)
    if not isinstance(material_change, bool):
        raise InvalidInput("material_change must be a boolean.")
    with service_transaction(session):
        require_platform_role(session, context, *_DRAFT_LEGAL)
        document = document_by_code(session, document_code)
        session.refresh(document, with_for_update=True)
        taken = session.scalar(
            select(LegalDocumentVersion.id).where(
                LegalDocumentVersion.document_id == document.id,
                LegalDocumentVersion.language == lang,
                LegalDocumentVersion.version_label == label,
                LegalDocumentVersion.status != DISCARDED,
            )
        )
        if taken is not None:
            raise Conflict("This version label is already used for the document and language.")
        version = LegalDocumentVersion(
            document_id=document.id,
            version_label=label,
            language=lang,
            title=clean_title,
            content=text,
            content_sha256=content_hash(text),
            material_change=material_change,
            status=DRAFT,
            created_by_user_id=context.actor_user_id,
        )
        session.add(version)
        session.flush()
        platform_event(
            session,
            context,
            "legal_document_version.drafted",
            version,
            changes={
                "document_code": document.document_code,
                "version_label": label,
                "language": lang,
                "content_sha256": version.content_sha256,
            },
        )
    return version


def _locked_version(
    session: Session, version_id: int, expected_row_version: int
) -> tuple[LegalDocument, LegalDocumentVersion]:
    if (
        not isinstance(expected_row_version, int)
        or isinstance(expected_row_version, bool)
        or expected_row_version < 1
    ):
        raise InvalidInput("expected_row_version must be a positive integer.")
    document_id = session.scalar(
        select(LegalDocumentVersion.document_id).where(LegalDocumentVersion.id == version_id)
    )
    if document_id is None:
        raise NotFound("Legal document version not found.")
    # Publications of one document are serialized on its row.
    document = session.scalar(
        select(LegalDocument).where(LegalDocument.id == document_id).with_for_update()
    )
    version = session.scalar(
        select(LegalDocumentVersion)
        .where(LegalDocumentVersion.id == version_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if version.row_version != expected_row_version:
        raise Conflict("The version was changed by someone else; reload it.")
    if version.status != DRAFT:
        raise Conflict("Only a draft can be changed; a published version is immutable.")
    return document, version


@authority_operation
def discard_draft(
    session: Session, context: PlatformContext, *, version_id: int, expected_row_version: int
) -> LegalDocumentVersion:
    _platform(context)
    with service_transaction(session):
        require_platform_role(session, context, *_DRAFT_LEGAL)
        _, version = _locked_version(session, version_id, expected_row_version)
        version.status = DISCARDED
        platform_event(session, context, "legal_document_version.discarded", version)
    return version


@authority_operation
def publish(
    session: Session,
    context: PlatformContext,
    *,
    version_id: int,
    expected_row_version: int,
    effective_from: datetime | None = None,
) -> LegalDocumentVersion:
    """Publish a draft. It takes effect at ``effective_from`` (default: now), which may
    not be in the past or before the version it supersedes."""
    _platform(context)
    effective = None if effective_from is None else instant_value(effective_from, "effective_from")
    with service_transaction(session):
        require_platform_role(session, context, *_PUBLISH_LEGAL)
        document, version = _locked_version(session, version_id, expected_row_version)
        now = session.scalar(select(UTC_NOW))
        effective = effective or now
        if effective < now:
            raise InvalidInput("effective_from may not be in the past.")
        previous = session.scalar(
            select(LegalDocumentVersion)
            .where(
                LegalDocumentVersion.document_id == document.id,
                LegalDocumentVersion.language == version.language,
                LegalDocumentVersion.status == PUBLISHED,
            )
            .order_by(LegalDocumentVersion.effective_from.desc(), LegalDocumentVersion.id.desc())
            .limit(1)
        )
        if previous is not None and effective < previous.effective_from:
            raise InvalidInput("effective_from may not precede the version it supersedes.")
        version.status = PUBLISHED
        version.published_at = now
        version.published_by_user_id = context.actor_user_id
        version.effective_from = effective
        version.supersedes_version_id = None if previous is None else previous.id
        platform_event(
            session,
            context,
            "legal_document_version.published",
            version,
            changes={
                "document_code": document.document_code,
                "version_label": version.version_label,
                "language": version.language,
                "effective_from": effective,
                "supersedes_version_id": version.supersedes_version_id,
                "content_sha256": version.content_sha256,
            },
        )
    return version
