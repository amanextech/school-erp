"""Legal documents, policy acceptance, consent and data-rights requests
(LEGAL-001 / PRIVACY-001, PRIVACY-LEGAL-001-BE).

Seven new tables, two nullable columns on the registration intents, three platform roles
(held only when given explicitly) and two tenant permissions.

Nothing is published here. ``legal_document`` receives one row per document code and
**no versions**; drafts and publication happen only through the authorized platform
roles. The processing-purpose catalogue is seeded with the account and authentication
purposes the product actually performs; every legal basis is ``REVIEW_REQUIRED``
pending qualified legal review. No acceptance or consent is written for existing
accounts: evidence is never fabricated retroactively.

Additive and forward-safe: no existing row is changed or removed, except that every
protected administrator role is given the two new permissions (and that is audited),
as migration 0004 did for ``audit.view``. The downgrade refuses while any legal,
consent or request evidence, new-role assignment or custom grant exists.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import mysql

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copies: this migration must not change when the application does.
DOCUMENTS = (
    ("PRIVACY_POLICY", "PUBLIC"),
    ("TERMS_OF_SERVICE", "PUBLIC"),
    ("COOKIE_POLICY", "PUBLIC"),
    ("DATA_COLLECTION_NOTICE", "PUBLIC"),
    ("DATA_RIGHTS_GRIEVANCE_POLICY", "PUBLIC"),
    ("SECURITY_PRIVACY_STATEMENT", "PUBLIC"),
    ("ACCEPTABLE_USE_POLICY", "PUBLIC"),
    ("INSTITUTIONAL_DPA", "INTERNAL"),
    ("PARENTAL_CONSENT_NOTICE", "INTERNAL"),
    ("DATA_RETENTION_POLICY", "INTERNAL"),
    ("BREACH_RESPONSE_POLICY", "INTERNAL"),
)
_REVIEW = "Classification pending qualified legal review (consent or a legitimate use)."
PURPOSES = (
    (
        "ACCOUNT_REGISTRATION",
        "Create and maintain a VEENAKSHARA account.",
        ["first and last name", "username", "login email address", "mobile number"],
        "PLATFORM_ACCOUNT",
        "DATA_COLLECTION_NOTICE",
    ),
    (
        "AUTHENTICATION_AND_SESSIONS",
        "Sign in, keep and revoke sessions, re-authenticate and recover access.",
        ["password hash", "one-time code records", "session records", "sign-in method"],
        "PLATFORM_ACCOUNT",
        "DATA_COLLECTION_NOTICE",
    ),
    (
        "CONTACT_VERIFICATION",
        "Verify an email address or mobile number with a one-time code.",
        ["login email address", "mobile number", "verification status"],
        "PLATFORM_ACCOUNT",
        "DATA_COLLECTION_NOTICE",
    ),
    (
        "SECURITY_AND_ABUSE_PREVENTION",
        "Rate-limit requests and keep audit and security records.",
        ["account identifier", "network address (transient, rate limiting)",
         "audit and security event records"],
        "PLATFORM_ACCOUNT",
        "PRIVACY_POLICY",
    ),
    (
        "BOT_PROTECTION",
        (
            "Check that registration, sign-in and recovery requests come from a person"
            " (Cloudflare Turnstile)."
        ),
        ["browser and device signals processed by Cloudflare",
         "challenge outcome (VEENAKSHARA keeps no token)"],
        "EXTERNAL_PROVIDER",
        "PRIVACY_POLICY",
    ),
    (
        "INSTITUTIONAL_ACCESS",
        "Give a person access to an institution through invitations, memberships and roles.",
        ["institutional membership", "roles and school access", "invitation records"],
        "INSTITUTIONAL",
        "PRIVACY_POLICY",
    ),
)
PERMISSIONS = (
    ("privacy_request.view", "View data-rights and grievance requests"),
    ("privacy_request.manage", "Handle data-rights and grievance requests"),
)
NEW_PLATFORM_ROLES = ("PLATFORM_LEGAL_EDITOR", "PLATFORM_LEGAL_PUBLISHER", "PLATFORM_PRIVACY")
OLD_PLATFORM_ROLES = ("PLATFORM_OWNER", "PLATFORM_SUPPORT", "PLATFORM_SECURITY")
PLATFORM_ROLE_CHECK = "ck_platform_role_assignment_role"
# Children first.
TABLES = (
    "privacy_request_event",
    "privacy_request",
    "consent_record",
    "policy_acceptance",
    "processing_purpose",
    "legal_document_version",
    "legal_document",
)
OPTIONS = {
    "mariadb_charset": "utf8mb4",
    "mariadb_collate": "utf8mb4_unicode_ci",
    "mariadb_engine": "InnoDB",
}
ID = mysql.BIGINT(unsigned=True)
INSTANT = mysql.DATETIME(fsp=6)
STATUS = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=24)
CODE = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=40)
NOW = sa.text("CURRENT_TIMESTAMP(6)")
UTC_NOW = sa.text("(utc_timestamp(6))")


def _in(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _platform_roles(*roles: str) -> None:
    op.drop_constraint(op.f(PLATFORM_ROLE_CHECK), "platform_role_assignment", type_="check")
    op.create_check_constraint(
        op.f(PLATFORM_ROLE_CHECK), "platform_role_assignment", _in("role_code", roles)
    )


def _tracked() -> list[sa.Column]:
    return [
        sa.Column("id", ID, autoincrement=True, nullable=False),
        sa.Column("created_at", INSTANT, server_default=NOW, nullable=False),
        sa.Column("updated_at", INSTANT, server_default=NOW, nullable=False),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
    ]


def _created() -> list[sa.Column]:
    return [
        sa.Column("id", ID, autoincrement=True, nullable=False),
        sa.Column("created_at", INSTANT, server_default=NOW, nullable=False),
    ]


def _create_tables() -> None:
    op.create_table(
        "legal_document",
        *_created(),
        sa.Column("document_code", CODE, nullable=False),
        sa.Column("audience", STATUS, nullable=False),
        sa.CheckConstraint(_in("audience", ("PUBLIC", "INTERNAL")), name=op.f("ck_legal_document_audience")),
        sa.CheckConstraint(_in("document_code", [c for c, _ in DOCUMENTS]), name=op.f("ck_legal_document_code")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_legal_document")),
        sa.UniqueConstraint("document_code", name=op.f("uq_legal_document_document_code")),
        **OPTIONS,
    )
    op.create_table(
        "legal_document_version",
        *_tracked(),
        sa.Column("document_id", ID, nullable=False),
        sa.Column("version_label", sa.String(length=20), nullable=False),
        sa.Column("language", mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=8), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content", mysql.MEDIUMTEXT(), nullable=False),
        sa.Column("content_sha256", mysql.CHAR(charset="ascii", collation="ascii_bin", length=64), nullable=False),
        sa.Column("material_change", sa.Boolean(create_constraint=False), nullable=False),
        sa.Column("status", STATUS, nullable=False),
        sa.Column("effective_from", INSTANT, nullable=True),
        sa.Column("supersedes_version_id", ID, nullable=True),
        sa.Column("created_by_user_id", ID, nullable=False),
        sa.Column("published_at", INSTANT, nullable=True),
        sa.Column("published_by_user_id", ID, nullable=True),
        sa.Column("live_marker", mysql.TINYINT(), sa.Computed("IF(status <> 'DISCARDED', 1, NULL)", persisted=True), nullable=True),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(content)) > 0", name=op.f("ck_legal_document_version_content")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(title)) > 0", name=op.f("ck_legal_document_version_title")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(version_label)) > 0", name=op.f("ck_legal_document_version_label")),
        sa.CheckConstraint("CHAR_LENGTH(content_sha256) = 64", name=op.f("ck_legal_document_version_hash")),
        sa.CheckConstraint("CHAR_LENGTH(language) BETWEEN 2 AND 8", name=op.f("ck_legal_document_version_language")),
        sa.CheckConstraint(
            "(status = 'PUBLISHED') = (published_at IS NOT NULL"
            " AND published_by_user_id IS NOT NULL AND effective_from IS NOT NULL)",
            name=op.f("ck_legal_document_version_published"),
        ),
        sa.CheckConstraint(_in("status", ("DRAFT", "PUBLISHED", "DISCARDED")), name=op.f("ck_legal_document_version_status")),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["user_account.id"], name=op.f("fk_legal_document_version_created_by_user_id_user_account")),
        sa.ForeignKeyConstraint(["document_id"], ["legal_document.id"], name=op.f("fk_legal_document_version_document_id_legal_document")),
        sa.ForeignKeyConstraint(["published_by_user_id"], ["user_account.id"], name=op.f("fk_legal_document_version_published_by_user_id_user_account")),
        sa.ForeignKeyConstraint(["supersedes_version_id"], ["legal_document_version.id"], name="fk_legal_document_version_supersedes"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_legal_document_version")),
        sa.UniqueConstraint("document_id", "language", "version_label", "live_marker", name="uq_legal_document_version_label"),
        **OPTIONS,
    )
    op.create_index("ix_legal_document_version_current", "legal_document_version", ["document_id", "language", "status", "effective_from"], unique=False)
    op.create_table(
        "processing_purpose",
        *_created(),
        sa.Column("purpose_code", CODE, nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("data_categories", sa.JSON(), nullable=False),
        sa.Column("processing_context", CODE, nullable=False),
        sa.Column("legal_basis", STATUS, nullable=False),
        sa.Column("legal_basis_note", sa.String(length=500), nullable=True),
        sa.Column("notice_document_id", ID, nullable=False),
        sa.Column("consent_required", sa.Boolean(create_constraint=False), nullable=False),
        sa.Column("is_optional", sa.Boolean(create_constraint=False), nullable=False),
        sa.Column("status", STATUS, nullable=False),
        sa.CheckConstraint(_in("legal_basis", ("CONSENT", "LEGITIMATE_USE", "REVIEW_REQUIRED")), name=op.f("ck_processing_purpose_basis")),
        sa.CheckConstraint("consent_required = 0 OR legal_basis <> 'LEGITIMATE_USE'", name=op.f("ck_processing_purpose_consent_basis")),
        sa.CheckConstraint(
            _in("processing_context", ("PLATFORM_ACCOUNT", "INSTITUTIONAL", "PROCESSOR_FOR_INSTITUTION", "EXTERNAL_PROVIDER")),
            name=op.f("ck_processing_purpose_context"),
        ),
        sa.CheckConstraint("is_optional = 0 OR consent_required = 1", name=op.f("ck_processing_purpose_optional")),
        sa.CheckConstraint(_in("status", ("ACTIVE", "RETIRED")), name=op.f("ck_processing_purpose_status")),
        sa.ForeignKeyConstraint(["notice_document_id"], ["legal_document.id"], name=op.f("fk_processing_purpose_notice_document_id_legal_document")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_processing_purpose")),
        sa.UniqueConstraint("purpose_code", name=op.f("uq_processing_purpose_purpose_code")),
        **OPTIONS,
    )
    op.create_table(
        "policy_acceptance",
        sa.Column("id", ID, autoincrement=True, nullable=False),
        sa.Column("correlation_id", mysql.CHAR(length=36), nullable=False),
        sa.Column("user_id", ID, nullable=False),
        sa.Column("document_version_id", ID, nullable=False),
        sa.Column("action", STATUS, nullable=False),
        sa.Column("context", STATUS, nullable=False),
        sa.Column("occurred_at", INSTANT, server_default=UTC_NOW, nullable=False),
        sa.CheckConstraint(_in("action", ("ACKNOWLEDGED", "ACCEPTED")), name=op.f("ck_policy_acceptance_action")),
        sa.CheckConstraint(_in("context", ("REGISTRATION", "ACCOUNT")), name=op.f("ck_policy_acceptance_context")),
        sa.ForeignKeyConstraint(["document_version_id"], ["legal_document_version.id"], name=op.f("fk_policy_acceptance_document_version_id_legal_document_version")),
        sa.ForeignKeyConstraint(["user_id"], ["user_account.id"], name=op.f("fk_policy_acceptance_user_id_user_account")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_acceptance")),
        sa.UniqueConstraint("user_id", "document_version_id", "action", name=op.f("uq_policy_acceptance_user_id_document_version_id_action")),
        **OPTIONS,
    )
    op.create_index("ix_policy_acceptance_user", "policy_acceptance", ["user_id", "id"], unique=False)
    op.create_table(
        "consent_record",
        sa.Column("id", ID, autoincrement=True, nullable=False),
        sa.Column("correlation_id", mysql.CHAR(length=36), nullable=False),
        sa.Column("user_id", ID, nullable=False),
        sa.Column("purpose_id", ID, nullable=False),
        sa.Column("notice_version_id", ID, nullable=False),
        sa.Column("event_type", STATUS, nullable=False),
        sa.Column("context", STATUS, nullable=False),
        sa.Column("occurred_at", INSTANT, server_default=UTC_NOW, nullable=False),
        sa.CheckConstraint(_in("context", ("REGISTRATION", "ACCOUNT")), name=op.f("ck_consent_record_context")),
        sa.CheckConstraint(_in("event_type", ("GRANTED", "WITHDRAWN")), name=op.f("ck_consent_record_event")),
        sa.ForeignKeyConstraint(["notice_version_id"], ["legal_document_version.id"], name=op.f("fk_consent_record_notice_version_id_legal_document_version")),
        sa.ForeignKeyConstraint(["purpose_id"], ["processing_purpose.id"], name=op.f("fk_consent_record_purpose_id_processing_purpose")),
        sa.ForeignKeyConstraint(["user_id"], ["user_account.id"], name=op.f("fk_consent_record_user_id_user_account")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_consent_record")),
        **OPTIONS,
    )
    op.create_index("ix_consent_record_user_purpose", "consent_record", ["user_id", "purpose_id", "id"], unique=False)
    closed = "status IN ('RESOLVED', 'REJECTED', 'WITHDRAWN')"
    statuses = ("SUBMITTED", "IN_REVIEW", "AWAITING_REQUESTER", "RESOLVED", "REJECTED", "WITHDRAWN")
    op.create_table(
        "privacy_request",
        *_tracked(),
        sa.Column("reference", mysql.CHAR(charset="ascii", collation="ascii_bin", length=12), nullable=False),
        sa.Column("user_id", ID, nullable=False),
        sa.Column("category", STATUS, nullable=False),
        sa.Column("processing_context", CODE, nullable=False),
        sa.Column("organization_id", ID, nullable=True),
        sa.Column("details", sa.Text(), nullable=False),
        sa.Column("status", STATUS, nullable=False),
        sa.Column("closed_at", INSTANT, nullable=True),
        sa.Column("request_key", mysql.CHAR(charset="ascii", collation="ascii_bin", length=36), nullable=True),
        sa.CheckConstraint(
            _in("category", ("ACCESS", "CORRECTION", "COMPLETION_UPDATE", "ERASURE", "CONSENT", "GRIEVANCE", "NOMINATION")),
            name=op.f("ck_privacy_request_category"),
        ),
        sa.CheckConstraint(f"({closed}) = (closed_at IS NOT NULL)", name=op.f("ck_privacy_request_closed")),
        sa.CheckConstraint(_in("processing_context", ("PLATFORM_ACCOUNT", "INSTITUTIONAL")), name=op.f("ck_privacy_request_context")),
        sa.CheckConstraint("CHAR_LENGTH(TRIM(details)) BETWEEN 1 AND 2000", name=op.f("ck_privacy_request_details")),
        sa.CheckConstraint("(processing_context = 'INSTITUTIONAL') = (organization_id IS NOT NULL)", name=op.f("ck_privacy_request_organization")),
        sa.CheckConstraint(_in("status", statuses), name=op.f("ck_privacy_request_status")),
        sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], name=op.f("fk_privacy_request_organization_id_organization")),
        sa.ForeignKeyConstraint(["user_id"], ["user_account.id"], name=op.f("fk_privacy_request_user_id_user_account")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_privacy_request")),
        sa.UniqueConstraint("reference", name=op.f("uq_privacy_request_reference")),
        sa.UniqueConstraint("user_id", "request_key", name=op.f("uq_privacy_request_user_id_request_key")),
        **OPTIONS,
    )
    op.create_index("ix_privacy_request_context", "privacy_request", ["processing_context", "status", "id"], unique=False)
    op.create_index("ix_privacy_request_organization", "privacy_request", ["organization_id", "status", "id"], unique=False)
    op.create_index("ix_privacy_request_user", "privacy_request", ["user_id", "id"], unique=False)
    op.create_table(
        "privacy_request_event",
        sa.Column("id", ID, autoincrement=True, nullable=False),
        sa.Column("correlation_id", mysql.CHAR(length=36), nullable=False),
        sa.Column("request_id", ID, nullable=False),
        sa.Column("actor_type", STATUS, nullable=False),
        sa.Column("actor_user_id", ID, nullable=False),
        sa.Column("from_status", STATUS, nullable=True),
        sa.Column("to_status", STATUS, nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("occurred_at", INSTANT, server_default=UTC_NOW, nullable=False),
        sa.CheckConstraint(_in("actor_type", ("REQUESTER", "TENANT_USER", "PLATFORM_OPERATOR")), name=op.f("ck_privacy_request_event_actor")),
        sa.CheckConstraint(f"from_status IS NULL OR {_in('from_status', statuses)}", name=op.f("ck_privacy_request_event_from_status")),
        sa.CheckConstraint("note IS NULL OR CHAR_LENGTH(note) <= 2000", name=op.f("ck_privacy_request_event_note")),
        sa.CheckConstraint(_in("to_status", statuses), name=op.f("ck_privacy_request_event_to_status")),
        sa.ForeignKeyConstraint(["actor_user_id"], ["user_account.id"], name=op.f("fk_privacy_request_event_actor_user_id_user_account")),
        sa.ForeignKeyConstraint(["request_id"], ["privacy_request.id"], name=op.f("fk_privacy_request_event_request_id_privacy_request")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_privacy_request_event")),
        **OPTIONS,
    )
    op.create_index("ix_privacy_request_event_request", "privacy_request_event", ["request_id", "id"], unique=False)


def _seed() -> None:
    bind = op.get_bind()
    document = sa.table("legal_document", sa.column("document_code"), sa.column("audience"))
    op.bulk_insert(document, [{"document_code": c, "audience": a} for c, a in DOCUMENTS])
    ids = dict(bind.execute(sa.text("SELECT document_code, id FROM legal_document")).all())
    purpose = sa.table(
        "processing_purpose",
        sa.column("purpose_code"),
        sa.column("description"),
        sa.column("data_categories", sa.JSON),
        sa.column("processing_context"),
        sa.column("legal_basis"),
        sa.column("legal_basis_note"),
        sa.column("notice_document_id"),
        sa.column("consent_required"),
        sa.column("is_optional"),
        sa.column("status"),
    )
    op.bulk_insert(
        purpose,
        [
            {
                "purpose_code": code,
                "description": description,
                "data_categories": categories,
                "processing_context": processing_context,
                "legal_basis": "REVIEW_REQUIRED",
                "legal_basis_note": _REVIEW,
                "notice_document_id": ids[notice],
                "consent_required": False,
                "is_optional": False,
                "status": "ACTIVE",
            }
            for code, description, categories, processing_context, notice in PURPOSES
        ],
    )
    permission = sa.table(
        "permission",
        sa.column("code"),
        sa.column("resource"),
        sa.column("action"),
        sa.column("description"),
    )
    op.bulk_insert(
        permission,
        [
            {"code": c, "resource": c.split(".")[0], "action": c.split(".")[1], "description": d}
            for c, d in PERMISSIONS
        ],
    )
    codes = ", ".join(f"'{c}'" for c, _ in PERMISSIONS)
    op.execute(
        "INSERT INTO role_permission (organization_id, role_id, permission_id,"
        " grant_status, row_version)"
        " SELECT role.organization_id, role.id, permission.id, 'ACTIVE', 1"
        " FROM role CROSS JOIN permission"
        f" WHERE role.is_system_role = 1 AND permission.code IN ({codes})"
    )
    op.execute(
        "INSERT INTO audit_event (organization_id, actor_type, action_code, subject_kind,"
        " subject_id, outcome, changes_json, correlation_id)"
        " SELECT organization_id, 'SYSTEM', 'role.permissions_changed', 'role', id,"
        " 'SUCCESS', JSON_OBJECT('added', JSON_ARRAY("
        + codes
        + "), 'migration', '0021'), UUID() FROM role WHERE is_system_role = 1"
    )


def upgrade() -> None:
    _create_tables()
    for table in ("email_registration_intent", "mobile_registration_intent"):
        op.add_column(table, sa.Column("legal_acceptance_json", sa.JSON(), nullable=True))
    _platform_roles(*OLD_PLATFORM_ROLES, *NEW_PLATFORM_ROLES)
    _seed()


def downgrade() -> None:
    """For disposable databases. Refuses to destroy legal or privacy evidence."""
    codes = ", ".join(f"'{c}'" for c, _ in PERMISSIONS)
    roles = ", ".join(f"'{r}'" for r in NEW_PLATFORM_ROLES)
    if not context.is_offline_mode():
        blockers = {
            table: f"SELECT 1 FROM {table} LIMIT 1"
            for table in ("legal_document_version", "policy_acceptance", "consent_record", "privacy_request", "privacy_request_event")
        }
        blockers["legal or privacy platform role assignments"] = (
            f"SELECT 1 FROM platform_role_assignment WHERE role_code IN ({roles}) LIMIT 1"
        )
        blockers["custom roles holding privacy_request permissions"] = (
            "SELECT 1 FROM role_permission rp JOIN permission p ON p.id = rp.permission_id"
            " JOIN role r ON r.id = rp.role_id"
            f" WHERE p.code IN ({codes}) AND r.is_system_role = 0 LIMIT 1"
        )
        for table in ("email_registration_intent", "mobile_registration_intent"):
            blockers[f"{table} legal acknowledgements"] = (
                f"SELECT 1 FROM {table} WHERE legal_acceptance_json IS NOT NULL LIMIT 1"
            )
        for what, query in blockers.items():
            if op.get_bind().scalar(sa.text(query)):
                raise RuntimeError(f"Refusing to downgrade: {what} would be lost.")
    op.execute(
        "DELETE rp FROM role_permission rp JOIN permission p ON p.id = rp.permission_id"
        f" WHERE p.code IN ({codes})"
    )
    op.execute(f"DELETE FROM permission WHERE code IN ({codes})")
    _platform_roles(*OLD_PLATFORM_ROLES)
    for table in ("email_registration_intent", "mobile_registration_intent"):
        op.drop_column(table, "legal_acceptance_json")
    for table in TABLES:
        op.drop_table(table)
