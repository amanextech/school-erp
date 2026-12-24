"""AUTH-032 to AUTH-034: transactional outbox, account activation and recovery.

* ``transactional_outbox``: durable messages that carry no code, link or password
  (security notices, invitation notices, security alerts).
* ``account_activation``: first-time activation credential, sent only to the invited address.
* ``account_recovery_case``: two-person assisted recovery for accounts without a contact.
* ``password_recovery_token``: recovery by one-time code (method, salt, HMAC, attempts).
* ``user_invitation`` and ``account_activation``: an invitation is addressed to an email
  address or a mobile number, never both.
* ``mobile_otp_challenge``: session-bound ``INVITATION`` code to accept a mobile invitation.
* ``account_recovery.manage`` permission, granted to the protected system role only; other
  roles receive it only when a Trust administrator adds it.

Additive: existing recovery rows become ``method = 'LINK'``. The downgrade refuses while any
new table holds rows or a code-method recovery exists.

Candidate migration ONLY: do NOT activate on persistent school_erp_dev without explicit
Product Owner approval.

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import Column, ForeignKeyConstraint, PrimaryKeyConstraint, String, text
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, INTEGER, VARBINARY, VARCHAR

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None

_OPTIONS = {
    "mariadb_engine": "InnoDB",
    "mariadb_charset": "utf8mb4",
    "mariadb_collate": "utf8mb4_unicode_ci",
}
_ID = BIGINT(unsigned=True)
_STATUS = VARCHAR(24, charset="utf8mb4", collation="utf8mb4_nopad_bin")
_INSTANT = DATETIME(fsp=6)
_HASH = VARBINARY(64)
_TABLES = ("account_recovery_case", "account_activation", "transactional_outbox")


def _common() -> tuple:
    now = text("CURRENT_TIMESTAMP(6)")
    return (
        Column("id", _ID, autoincrement=True, nullable=False),
        Column("created_at", _INSTANT, server_default=now, nullable=False),
        Column("updated_at", _INSTANT, server_default=now, nullable=False),
        Column("row_version", INTEGER(unsigned=True), nullable=False),
    )


def _column(name: str, kind, nullable: bool = False, **kwargs) -> Column:
    return Column(name, kind, nullable=nullable, **kwargs)


def _foreign(table: str, column: str, target: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        [column], [f"{target}.id"], name=op.f(f"fk_{table}_{column}_{target}")
    )


def _checks(table: str, **conditions: str) -> None:
    for name, condition in conditions.items():
        op.create_check_constraint(op.f(f"ck_{table}_{name}"), table, condition)


_PERMISSION = "account_recovery.manage"
_PURPOSES_0052 = "purpose IN ('REGISTRATION', 'LOGIN', 'REAUTH', 'PASSWORD_CHANGE')"
_PURPOSES_0053 = "purpose IN ('REGISTRATION', 'LOGIN', 'REAUTH', 'PASSWORD_CHANGE', 'INVITATION')"


def _binding(session_bound: str) -> str:
    return (
        "(purpose = 'REGISTRATION' AND registration_intent_id IS NOT NULL AND user_id IS NULL"
        " AND session_id IS NULL)"
        " OR (purpose = 'LOGIN' AND registration_intent_id IS NULL AND session_id IS NULL)"
        f" OR (purpose IN ({session_bound}) AND registration_intent_id IS NULL"
        " AND user_id IS NOT NULL AND session_id IS NOT NULL)"
    )


_BINDING_0052 = _binding("'REAUTH', 'PASSWORD_CHANGE'")
_BINDING_0053 = _binding("'REAUTH', 'PASSWORD_CHANGE', 'INVITATION'")


def _replace_mobile_checks(purposes: str, binding: str) -> None:
    table = "mobile_otp_challenge"
    for name, condition in (("purpose", purposes), ("purpose_binding", binding)):
        constraint = op.f(f"ck_{table}_{name}")
        op.drop_constraint(constraint, table, type_="check")
        op.create_check_constraint(constraint, table, condition)


def upgrade() -> None:
    table = "transactional_outbox"
    op.create_table(
        table,
        *_common(),
        _column("kind", _STATUS),
        _column("channel", _STATUS),
        _column("event", String(60)),
        _column("destination", String(254)),
        _column("user_id", _ID, True),
        _column("status", _STATUS),
        _column("attempts", INTEGER(unsigned=True)),
        _column("next_attempt_at", _INSTANT),
        _column("expires_at", _INSTANT),
        _column("last_outcome", String(40), True),
        _column("dedupe_key", String(120), True),
        PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
        _foreign(table, "user_id", "user_account"),
        **_OPTIONS,
    )
    _checks(
        table,
        kind="kind IN ('SECURITY_NOTICE', 'INVITATION', 'ALERT')",
        channel="channel IN ('EMAIL', 'SMS')",
        status="status IN ('PENDING', 'SENDING', 'SENT', 'FAILED', 'EXPIRED')",
    )
    op.create_unique_constraint(op.f(f"uq_{table}_dedupe_key"), table, ["dedupe_key"])
    op.create_index("ix_transactional_outbox_due", table, ["status", "next_attempt_at"])

    table = "account_activation"
    op.create_table(
        table,
        *_common(),
        _column("invitation_id", _ID, True),
        _column("operator_invitation_id", _ID, True),
        _column("email", String(254), True),
        _column("mobile", String(20), True),
        _column("token_hash", _HASH),
        _column("otp_salt", String(64)),
        _column("otp_hmac", _HASH),
        _column("status", _STATUS),
        _column("attempts_used", INTEGER(unsigned=True)),
        _column("code_expires_at", _INSTANT),
        _column("expires_at", _INSTANT),
        _column("cooldown_until", _INSTANT),
        _column("consumed_at", _INSTANT, True),
        PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
        _foreign(table, "invitation_id", "user_invitation"),
        _foreign(table, "operator_invitation_id", "platform_operator_invitation"),
        **_OPTIONS,
    )
    _checks(
        table,
        status="status IN ('PENDING', 'CONSUMED', 'EXPIRED', 'SUPERSEDED', 'LOCKED')",
        one_invitation="(invitation_id IS NULL) <> (operator_invitation_id IS NULL)",
        consumed="(status = 'CONSUMED') = (consumed_at IS NOT NULL)",
        one_contact="(email IS NULL) <> (mobile IS NULL)",
    )
    op.create_unique_constraint(op.f(f"uq_{table}_token_hash"), table, ["token_hash"])
    op.create_index("ix_account_activation_email", table, ["email", "status"])
    op.create_index("ix_account_activation_mobile", table, ["mobile", "status"])

    table = "account_recovery_case"
    op.create_table(
        table,
        *_common(),
        _column("case_number", String(12)),
        _column("user_id", _ID),
        _column("organization_id", _ID, True),
        _column("secret_hash", _HASH),
        _column("status", _STATUS),
        _column("expires_at", _INSTANT),
        _column("initiated_by_user_id", _ID, True),
        _column("identity_method", _STATUS, True),
        _column("evidence_reference", String(80), True),
        _column("approved_by_user_id", _ID, True),
        _column("approved_at", _INSTANT, True),
        _column("completed_at", _INSTANT, True),
        PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
        _foreign(table, "user_id", "user_account"),
        _foreign(table, "organization_id", "organization"),
        _foreign(table, "initiated_by_user_id", "user_account"),
        _foreign(table, "approved_by_user_id", "user_account"),
        **_OPTIONS,
    )
    _checks(
        table,
        status="status IN ('REQUESTED', 'VERIFIED', 'APPROVED', 'COMPLETED', 'CANCELLED')",
        separation="approved_by_user_id IS NULL OR (initiated_by_user_id IS NOT NULL"
        " AND approved_by_user_id <> initiated_by_user_id AND approved_by_user_id <> user_id)",
        not_self="initiated_by_user_id IS NULL OR initiated_by_user_id <> user_id",
        approved="status NOT IN ('APPROVED', 'COMPLETED') OR approved_at IS NOT NULL",
    )
    op.create_unique_constraint(op.f(f"uq_{table}_case_number"), table, ["case_number"])
    op.create_index("ix_account_recovery_case_user", table, ["user_id", "status"])

    table = "password_recovery_token"
    op.add_column(table, _column("method", _STATUS, server_default="LINK"))
    op.add_column(table, _column("otp_salt", String(64), True))
    op.add_column(table, _column("otp_hmac", _HASH, True))
    op.add_column(table, _column("attempts_used", INTEGER(unsigned=True), server_default="0"))
    _checks(table, method="method IN ('LINK', 'CODE')")

    op.add_column("user_invitation", _column("invited_mobile", String(20), True))
    op.alter_column("user_invitation", "invited_email", existing_type=String(254), nullable=True)
    _checks("user_invitation", one_contact="(invited_email IS NULL) <> (invited_mobile IS NULL)")

    _replace_mobile_checks(_PURPOSES_0053, _BINDING_0053)

    conn = op.get_bind()
    conn.execute(
        text(
            "INSERT INTO permission (code, resource, action, description) VALUES "
            "(:code, 'account_recovery', 'manage', 'Verify and approve assisted account recovery')"
        ),
        {"code": _PERMISSION},
    )
    conn.execute(
        text(
            "INSERT INTO role_permission "
            "(organization_id, role_id, permission_id, grant_status, row_version) "
            "SELECT r.organization_id, r.id, p.id, 'ACTIVE', 1 FROM role r "
            "JOIN permission p ON p.code = :code WHERE r.is_system_role = 1"
        ),
        {"code": _PERMISSION},
    )


def downgrade() -> None:
    conn = op.get_bind()
    held = sum(conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar_one() for t in _TABLES)
    held += conn.execute(
        text("SELECT COUNT(*) FROM password_recovery_token WHERE method = 'CODE'")
    ).scalar_one()
    held += conn.execute(
        text("SELECT COUNT(*) FROM user_invitation WHERE invited_mobile IS NOT NULL")
    ).scalar_one()
    held += conn.execute(
        text("SELECT COUNT(*) FROM mobile_otp_challenge WHERE purpose = 'INVITATION'")
    ).scalar_one()
    permission = "SELECT id FROM permission WHERE code = :code"
    held += conn.execute(
        text(
            "SELECT "
            "(SELECT COUNT(*) FROM role_permission rp JOIN role r ON r.id = rp.role_id "
            f"WHERE rp.permission_id IN ({permission}) AND r.is_system_role = 0) + "
            f"(SELECT COUNT(*) FROM user_permission_override WHERE permission_id IN ({permission})) + "
            f"(SELECT COUNT(*) FROM permission_delegation WHERE permission_id IN ({permission}))"
        ),
        {"code": _PERMISSION},
    ).scalar_one()
    if held:
        raise RuntimeError("Cannot downgrade 0053: activation, recovery or outbox rows exist.")
    for statement in (
        f"DELETE FROM role_permission WHERE permission_id IN ({permission})",
        "DELETE FROM permission WHERE code = :code",
    ):
        conn.execute(text(statement), {"code": _PERMISSION})
    _replace_mobile_checks(_PURPOSES_0052, _BINDING_0052)
    op.drop_constraint(op.f("ck_user_invitation_one_contact"), "user_invitation", type_="check")
    op.alter_column("user_invitation", "invited_email", existing_type=String(254), nullable=False)
    op.drop_column("user_invitation", "invited_mobile")
    op.drop_constraint(
        op.f("ck_password_recovery_token_method"), "password_recovery_token", type_="check"
    )
    for name in ("attempts_used", "otp_hmac", "otp_salt", "method"):
        op.drop_column("password_recovery_token", name)
    for table in _TABLES:
        op.drop_table(table)
