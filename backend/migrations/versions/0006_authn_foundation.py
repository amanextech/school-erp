"""Authentication foundation: external identities, sessions, and invitations.

Adds ``external_identity``, ``auth_session``, and ``user_invitation`` (M1B-A).
No login endpoints, OIDC verification, MFA, or notification delivery are enabled.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS = mysql.VARCHAR(charset="utf8mb4", collation="utf8mb4_nopad_bin", length=24)


def upgrade() -> None:
    op.create_table(
        "external_identity",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("issuer", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("status", _STATUS, nullable=False),
        sa.Column("linked_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("revoked_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("revocation_reason", sa.String(length=240), nullable=True),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name=op.f("ck_external_identity_status")),
        sa.CheckConstraint(
            "(status = 'REVOKED') = (revoked_at IS NOT NULL)",
            name=op.f("ck_external_identity_revoked"),
        ),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(issuer)) > 0 AND CHAR_LENGTH(TRIM(subject)) > 0",
            name=op.f("ck_external_identity_not_blank"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user_account.id"], name=op.f("fk_external_identity_user_id_user_account")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_external_identity")),
        sa.UniqueConstraint("issuer", "subject", name="uq_external_identity_issuer_subject"),
        sa.UniqueConstraint("user_id", "id", name="uq_external_identity_user"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )
    op.create_index("ix_external_identity_user", "external_identity", ["user_id", "status"])

    op.create_table(
        "auth_session",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("user_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("external_identity_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("token_hash", mysql.VARBINARY(length=64), nullable=False),
        sa.Column("status", _STATUS, nullable=False),
        sa.Column("issued_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("last_activity_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("revoked_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("revocation_reason", sa.String(length=240), nullable=True),
        sa.Column("mfa_verified_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("mfa_method", sa.String(length=32), nullable=True),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED')", name=op.f("ck_auth_session_status")),
        sa.CheckConstraint(
            "(status = 'REVOKED') = (revoked_at IS NOT NULL)",
            name=op.f("ck_auth_session_revoked"),
        ),
        sa.CheckConstraint("expires_at > issued_at", name=op.f("ck_auth_session_period")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user_account.id"], name=op.f("fk_auth_session_user_id_user_account")
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "external_identity_id"],
            ["external_identity.user_id", "external_identity.id"],
            name="fk_auth_session_external_identity",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_auth_session")),
        sa.UniqueConstraint("token_hash", name="uq_auth_session_token_hash"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )
    op.create_index("ix_auth_session_user_status", "auth_session", ["user_id", "status"])
    op.create_index("ix_auth_session_expires", "auth_session", ["expires_at"])

    op.create_table(
        "user_invitation",
        sa.Column("id", mysql.BIGINT(unsigned=True), autoincrement=True, nullable=False),
        sa.Column("organization_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("invited_email", sa.String(length=254), nullable=False),
        sa.Column("role_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("scope_type", _STATUS, nullable=False),
        sa.Column("school_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("invited_by_membership_id", mysql.BIGINT(unsigned=True), nullable=False),
        sa.Column("token_hash", mysql.VARBINARY(length=64), nullable=False),
        sa.Column("expires_at", mysql.DATETIME(fsp=6), nullable=False),
        sa.Column("status", _STATUS, nullable=False),
        sa.Column("revoked_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("revoked_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column("accepted_at", mysql.DATETIME(fsp=6), nullable=True),
        sa.Column("accepted_by_user_id", mysql.BIGINT(unsigned=True), nullable=True),
        sa.Column(
            "created_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            mysql.DATETIME(fsp=6),
            server_default=sa.text("CURRENT_TIMESTAMP(6)"),
            nullable=False,
        ),
        sa.Column("row_version", mysql.INTEGER(unsigned=True), nullable=False),
        sa.CheckConstraint(
            "(scope_type = 'TENANT' AND school_id IS NULL)"
            " OR (scope_type = 'SCHOOL' AND school_id IS NOT NULL)",
            name=op.f("ck_user_invitation_scope"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'ACCEPTED', 'REVOKED')", name=op.f("ck_user_invitation_status")
        ),
        sa.CheckConstraint(
            "(status = 'REVOKED') = (revoked_at IS NOT NULL)",
            name=op.f("ck_user_invitation_revoked"),
        ),
        sa.CheckConstraint(
            "(status = 'ACCEPTED') = (accepted_at IS NOT NULL)"
            " AND (status = 'ACCEPTED') = (accepted_by_user_id IS NOT NULL)",
            name=op.f("ck_user_invitation_accepted"),
        ),
        sa.CheckConstraint("expires_at > created_at", name=op.f("ck_user_invitation_period")),
        sa.CheckConstraint(
            "CHAR_LENGTH(TRIM(invited_email)) > 0", name=op.f("ck_user_invitation_not_blank")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organization.id"],
            name=op.f("fk_user_invitation_organization_id_organization"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "role_id"],
            ["role.organization_id", "role.id"],
            name="fk_user_invitation_role",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "school_id"],
            ["school.organization_id", "school.id"],
            name="fk_user_invitation_school",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "invited_by_membership_id"],
            ["organization_membership.organization_id", "organization_membership.id"],
            name="fk_user_invitation_inviter",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_user_id"],
            ["user_account.id"],
            name=op.f("fk_user_invitation_revoked_by_user_id_user_account"),
        ),
        sa.ForeignKeyConstraint(
            ["accepted_by_user_id"],
            ["user_account.id"],
            name=op.f("fk_user_invitation_accepted_by_user_id_user_account"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_invitation")),
        sa.UniqueConstraint("token_hash", name="uq_user_invitation_token_hash"),
        sa.UniqueConstraint("organization_id", "id", name="uq_user_invitation_org_id"),
        mariadb_charset="utf8mb4",
        mariadb_collate="utf8mb4_unicode_ci",
        mariadb_engine="InnoDB",
    )
    op.create_index("ix_user_invitation_org_status", "user_invitation", ["organization_id", "status"])
    op.create_index("ix_user_invitation_email", "user_invitation", ["organization_id", "invited_email"])


def downgrade() -> None:
    op.drop_index("ix_user_invitation_email", table_name="user_invitation")
    op.drop_index("ix_user_invitation_org_status", table_name="user_invitation")
    op.drop_table("user_invitation")

    op.drop_index("ix_auth_session_expires", table_name="auth_session")
    op.drop_index("ix_auth_session_user_status", table_name="auth_session")
    op.drop_table("auth_session")

    op.drop_index("ix_external_identity_user", table_name="external_identity")
    op.drop_table("external_identity")
