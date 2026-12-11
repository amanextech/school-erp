"""Legal documents, policy acceptance, consent and data-rights requests.

Seven tables, all keyed to the existing global ``user_account`` and, for institutional
requests, ``organization``. No table holds request headers, credentials, bot-check
tokens or device fingerprints.

* ``legal_document`` - one row per document code (Privacy Policy, Terms, ...), seeded by
  migration with **no versions**: nothing is published by a migration.
* ``legal_document_version`` - drafts and published versions. Title, content and hash
  are never updatable by any application identity (column grants), so a published
  text can only be replaced by a new version.
* ``processing_purpose`` - the catalogue of processing purposes, written by the
  migrator only (like the permission catalogue).
* ``policy_acceptance`` / ``consent_record`` / ``privacy_request_event`` - append-only
  evidence. Application identities insert named columns only (never ``id`` or
  ``occurred_at``), so evidence cannot be back-dated or edited.
* ``privacy_request`` - a data-rights or grievance request and its current status.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Computed,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import CHAR, MEDIUMTEXT, TINYINT, VARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.columns import ID, INSTANT, STATUS, TABLE_OPTIONS, Created, Tracked

# Binary, no-pad codes longer than STATUS allows.
CODE = VARCHAR(40, charset="utf8mb4", collation="utf8mb4_nopad_bin")
# No INSERT ... RETURNING: MariaDB would demand INSERT on the returned columns too.
_APPEND_ONLY = {**TABLE_OPTIONS, "implicit_returning": False}

# --- Document catalogue -------------------------------------------------------------

PRIVACY_POLICY = "PRIVACY_POLICY"
TERMS_OF_SERVICE = "TERMS_OF_SERVICE"
COOKIE_POLICY = "COOKIE_POLICY"
DATA_COLLECTION_NOTICE = "DATA_COLLECTION_NOTICE"
DATA_RIGHTS_GRIEVANCE_POLICY = "DATA_RIGHTS_GRIEVANCE_POLICY"
SECURITY_PRIVACY_STATEMENT = "SECURITY_PRIVACY_STATEMENT"
ACCEPTABLE_USE_POLICY = "ACCEPTABLE_USE_POLICY"
# Future documents: registered now so they never need a schema change, internal by
# default, so nothing appears publicly until a publisher deliberately decides.
INSTITUTIONAL_DPA = "INSTITUTIONAL_DPA"
PARENTAL_CONSENT_NOTICE = "PARENTAL_CONSENT_NOTICE"
DATA_RETENTION_POLICY = "DATA_RETENTION_POLICY"
BREACH_RESPONSE_POLICY = "BREACH_RESPONSE_POLICY"

PUBLIC = "PUBLIC"
INTERNAL = "INTERNAL"

# code -> audience. Changing an audience is a migration (a Product Owner decision).
DOCUMENTS: dict[str, str] = {
    PRIVACY_POLICY: PUBLIC,
    TERMS_OF_SERVICE: PUBLIC,
    COOKIE_POLICY: PUBLIC,
    DATA_COLLECTION_NOTICE: PUBLIC,
    DATA_RIGHTS_GRIEVANCE_POLICY: PUBLIC,
    SECURITY_PRIVACY_STATEMENT: PUBLIC,
    ACCEPTABLE_USE_POLICY: PUBLIC,
    INSTITUTIONAL_DPA: INTERNAL,
    PARENTAL_CONSENT_NOTICE: INTERNAL,
    DATA_RETENTION_POLICY: INTERNAL,
    BREACH_RESPONSE_POLICY: INTERNAL,
}

DRAFT = "DRAFT"
PUBLISHED = "PUBLISHED"
DISCARDED = "DISCARDED"

ACKNOWLEDGED = "ACKNOWLEDGED"
ACCEPTED = "ACCEPTED"

GRANTED = "GRANTED"
WITHDRAWN = "WITHDRAWN"

# --- Processing contexts ------------------------------------------------------------

# AMANEX as Data Fiduciary for its own platform accounts.
PLATFORM_ACCOUNT = "PLATFORM_ACCOUNT"
# The customer institution as Data Fiduciary.
INSTITUTIONAL = "INSTITUTIONAL"
# AMANEX processing on behalf of an institution (Data Processor).
PROCESSOR_FOR_INSTITUTION = "PROCESSOR_FOR_INSTITUTION"
# A third-party provider's own processing (for example Cloudflare Turnstile).
EXTERNAL_PROVIDER = "EXTERNAL_PROVIDER"
PROCESSING_CONTEXTS = (
    PLATFORM_ACCOUNT,
    INSTITUTIONAL,
    PROCESSOR_FOR_INSTITUTION,
    EXTERNAL_PROVIDER,
)

# Not consent-only. REVIEW_REQUIRED marks a classification awaiting qualified legal review.
LEGAL_BASES = ("CONSENT", "LEGITIMATE_USE", "REVIEW_REQUIRED")

# --- Data-rights and grievance requests ---------------------------------------------

REQUEST_CATEGORIES = (
    "ACCESS",
    "CORRECTION",
    "COMPLETION_UPDATE",
    "ERASURE",
    "CONSENT",
    "GRIEVANCE",
    "NOMINATION",
)
REQUEST_CONTEXTS = (PLATFORM_ACCOUNT, INSTITUTIONAL)
SUBMITTED = "SUBMITTED"
IN_REVIEW = "IN_REVIEW"
AWAITING_REQUESTER = "AWAITING_REQUESTER"
RESOLVED = "RESOLVED"
REJECTED = "REJECTED"
REQUEST_WITHDRAWN = "WITHDRAWN"
OPEN_STATUSES = (SUBMITTED, IN_REVIEW, AWAITING_REQUESTER)
CLOSED_STATUSES = (RESOLVED, REJECTED, REQUEST_WITHDRAWN)
REQUEST_STATUSES = OPEN_STATUSES + CLOSED_STATUSES


def _in(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class LegalDocument(Created, Base):
    __tablename__ = "legal_document"
    __table_args__ = (
        UniqueConstraint("document_code"),
        CheckConstraint(_in("document_code", DOCUMENTS), name="code"),
        CheckConstraint(_in("audience", (PUBLIC, INTERNAL)), name="audience"),
        TABLE_OPTIONS,
    )

    document_code: Mapped[str] = mapped_column(CODE)
    audience: Mapped[str] = mapped_column(STATUS)


class LegalDocumentVersion(Tracked, Base):
    __tablename__ = "legal_document_version"
    __table_args__ = (
        # A label is used once per document and language, discarded drafts excepted.
        UniqueConstraint(
            "document_id",
            "language",
            "version_label",
            "live_marker",
            name="uq_legal_document_version_label",
        ),
        CheckConstraint(_in("status", (DRAFT, PUBLISHED, DISCARDED)), name="status"),
        CheckConstraint(
            "(status = 'PUBLISHED') = (published_at IS NOT NULL"
            " AND published_by_user_id IS NOT NULL AND effective_from IS NOT NULL)",
            name="published",
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(version_label)) > 0", name="label"),
        CheckConstraint("CHAR_LENGTH(language) BETWEEN 2 AND 8", name="language"),
        CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name="title"),
        CheckConstraint("CHAR_LENGTH(TRIM(content)) > 0", name="content"),
        CheckConstraint("CHAR_LENGTH(content_sha256) = 64", name="hash"),
        Index(
            "ix_legal_document_version_current",
            "document_id",
            "language",
            "status",
            "effective_from",
        ),
        TABLE_OPTIONS,
    )

    document_id: Mapped[int] = mapped_column(ID, ForeignKey("legal_document.id"))
    version_label: Mapped[str] = mapped_column(String(20))
    language: Mapped[str] = mapped_column(
        VARCHAR(8, charset="utf8mb4", collation="utf8mb4_nopad_bin")
    )
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(MEDIUMTEXT)
    content_sha256: Mapped[str] = mapped_column(CHAR(64, charset="ascii", collation="ascii_bin"))
    material_change: Mapped[bool] = mapped_column(
        Boolean(create_constraint=False), default=False
    )
    status: Mapped[str] = mapped_column(STATUS, default=DRAFT)
    effective_from: Mapped[datetime | None] = mapped_column(INSTANT)
    supersedes_version_id: Mapped[int | None] = mapped_column(
        ID, ForeignKey("legal_document_version.id", name="fk_legal_document_version_supersedes")
    )
    created_by_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    published_at: Mapped[datetime | None] = mapped_column(INSTANT)
    published_by_user_id: Mapped[int | None] = mapped_column(ID, ForeignKey("user_account.id"))
    live_marker: Mapped[int | None] = mapped_column(
        TINYINT, Computed("IF(status <> 'DISCARDED', 1, NULL)", persisted=True)
    )


class ProcessingPurpose(Created, Base):
    """A processing purpose. Written by the migrator only, like the permission catalogue."""

    __tablename__ = "processing_purpose"
    __table_args__ = (
        UniqueConstraint("purpose_code"),
        CheckConstraint(_in("processing_context", PROCESSING_CONTEXTS), name="context"),
        CheckConstraint(_in("legal_basis", LEGAL_BASES), name="basis"),
        CheckConstraint(_in("status", ("ACTIVE", "RETIRED")), name="status"),
        # Optional processing is always consent-based, never a condition of anything.
        CheckConstraint("is_optional = 0 OR consent_required = 1", name="optional"),
        CheckConstraint(
            "consent_required = 0 OR legal_basis <> 'LEGITIMATE_USE'", name="consent_basis"
        ),
        TABLE_OPTIONS,
    )

    purpose_code: Mapped[str] = mapped_column(CODE)
    description: Mapped[str] = mapped_column(String(500))
    data_categories: Mapped[list[str]] = mapped_column(JSON)
    processing_context: Mapped[str] = mapped_column(CODE)
    legal_basis: Mapped[str] = mapped_column(STATUS)
    legal_basis_note: Mapped[str | None] = mapped_column(String(500))
    notice_document_id: Mapped[int] = mapped_column(ID, ForeignKey("legal_document.id"))
    consent_required: Mapped[bool] = mapped_column(Boolean(create_constraint=False))
    is_optional: Mapped[bool] = mapped_column(Boolean(create_constraint=False))
    status: Mapped[str] = mapped_column(STATUS, default="ACTIVE")


class _Evidence:
    id: Mapped[int] = mapped_column(ID, primary_key=True, autoincrement=True, sort_order=-1)
    correlation_id: Mapped[str] = mapped_column(CHAR(36))
    # Always the database clock in UTC.
    occurred_at: Mapped[datetime] = mapped_column(
        INSTANT, server_default=text("(utc_timestamp(6))"), sort_order=9
    )


class PolicyAcceptance(_Evidence, Base):
    """An account acknowledged or accepted one exact document version. Append-only."""

    __tablename__ = "policy_acceptance"
    __table_args__ = (
        # One record per account, version and action: a retried request adds nothing.
        UniqueConstraint("user_id", "document_version_id", "action"),
        CheckConstraint(_in("action", (ACKNOWLEDGED, ACCEPTED)), name="action"),
        CheckConstraint(_in("context", ("REGISTRATION", "ACCOUNT")), name="context"),
        Index("ix_policy_acceptance_user", "user_id", "id"),
        _APPEND_ONLY,
    )

    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    document_version_id: Mapped[int] = mapped_column(
        ID, ForeignKey("legal_document_version.id")
    )
    action: Mapped[str] = mapped_column(STATUS)
    context: Mapped[str] = mapped_column(STATUS)


class ConsentRecord(_Evidence, Base):
    """A grant or withdrawal of consent for one purpose under one notice. Append-only."""

    __tablename__ = "consent_record"
    __table_args__ = (
        CheckConstraint(_in("event_type", (GRANTED, WITHDRAWN)), name="event"),
        CheckConstraint(_in("context", ("REGISTRATION", "ACCOUNT")), name="context"),
        Index("ix_consent_record_user_purpose", "user_id", "purpose_id", "id"),
        _APPEND_ONLY,
    )

    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    purpose_id: Mapped[int] = mapped_column(ID, ForeignKey("processing_purpose.id"))
    notice_version_id: Mapped[int] = mapped_column(ID, ForeignKey("legal_document_version.id"))
    event_type: Mapped[str] = mapped_column(STATUS)
    context: Mapped[str] = mapped_column(STATUS)


class PrivacyRequest(Tracked, Base):
    """A data-rights or grievance request. Its history is ``privacy_request_event``."""

    __tablename__ = "privacy_request"
    __table_args__ = (
        UniqueConstraint("reference"),
        UniqueConstraint("user_id", "request_key"),
        CheckConstraint(_in("category", REQUEST_CATEGORIES), name="category"),
        CheckConstraint(_in("processing_context", REQUEST_CONTEXTS), name="context"),
        CheckConstraint(
            "(processing_context = 'INSTITUTIONAL') = (organization_id IS NOT NULL)",
            name="organization",
        ),
        CheckConstraint(_in("status", REQUEST_STATUSES), name="status"),
        CheckConstraint(
            f"({_in('status', CLOSED_STATUSES)}) = (closed_at IS NOT NULL)", name="closed"
        ),
        CheckConstraint("CHAR_LENGTH(TRIM(details)) BETWEEN 1 AND 2000", name="details"),
        Index("ix_privacy_request_user", "user_id", "id"),
        Index("ix_privacy_request_organization", "organization_id", "status", "id"),
        Index("ix_privacy_request_context", "processing_context", "status", "id"),
        TABLE_OPTIONS,
    )

    reference: Mapped[str] = mapped_column(CHAR(12, charset="ascii", collation="ascii_bin"))
    user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    category: Mapped[str] = mapped_column(STATUS)
    processing_context: Mapped[str] = mapped_column(CODE)
    organization_id: Mapped[int | None] = mapped_column(ID, ForeignKey("organization.id"))
    details: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(STATUS, default=SUBMITTED)
    closed_at: Mapped[datetime | None] = mapped_column(INSTANT)
    # Optional client key: a retried submission returns the first request.
    request_key: Mapped[str | None] = mapped_column(
        CHAR(36, charset="ascii", collation="ascii_bin")
    )


class PrivacyRequestEvent(_Evidence, Base):
    """One step in a request's history, visible to the requester. Append-only."""

    __tablename__ = "privacy_request_event"
    __table_args__ = (
        CheckConstraint(
            _in("actor_type", ("REQUESTER", "TENANT_USER", "PLATFORM_OPERATOR")), name="actor"
        ),
        CheckConstraint(_in("to_status", REQUEST_STATUSES), name="to_status"),
        CheckConstraint(
            f"from_status IS NULL OR {_in('from_status', REQUEST_STATUSES)}", name="from_status"
        ),
        CheckConstraint("note IS NULL OR CHAR_LENGTH(note) <= 2000", name="note"),
        Index("ix_privacy_request_event_request", "request_id", "id"),
        _APPEND_ONLY,
    )

    request_id: Mapped[int] = mapped_column(ID, ForeignKey("privacy_request.id"))
    actor_type: Mapped[str] = mapped_column(STATUS)
    actor_user_id: Mapped[int] = mapped_column(ID, ForeignKey("user_account.id"))
    from_status: Mapped[str | None] = mapped_column(STATUS)
    to_status: Mapped[str] = mapped_column(STATUS)
    note: Mapped[str | None] = mapped_column(Text)
