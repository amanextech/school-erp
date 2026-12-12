"""Unapplied-only candidate for revision 0022. Kept outside Alembic's active versions.

Promote only after confirming the original 0022 is unapplied in every relevant
persistent environment. See docs/SCHOOL-FOUNDATION-002-CLOSURE.md.
"""

from __future__ import annotations

from alembic import context, op
from sqlalchemy import text
from sqlalchemy.engine import Connection

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

INVITE = "membership.invite_school"
ASSIGN = "role.assign"
SCHOOL_CODES = frozenset({
    "organization.view", "school.view", "school.manage", "campus.view",
    "membership.view", INVITE, "role.view", ASSIGN, "audit.view",
})


def _targets(value: str) -> set[tuple[int, int]]:
    if value == "none":
        return set()
    results = set()
    for item in value.split(","):
        parts = item.split(":")
        if len(parts) != 2 or any(not p.isascii() or not p.isdecimal() or int(p) < 1 for p in parts):
            raise RuntimeError("Supply approved school_admin_targets=org_id:role_id[,org_id:role_id] or none.")
        results.add((int(parts[0]), int(parts[1])))
    return results


def _approved_role(db: Connection, org: int, role: int) -> None:
    params = {"org": org, "role": role}
    candidate = db.execute(text(
        "SELECT id FROM role WHERE organization_id=:org AND id=:role "
        "AND role_code='SCHOOL_ADMINISTRATOR' AND status='ACTIVE' AND is_system_role=0"
    ), params).scalar()
    current_school = db.execute(text(
        "SELECT a.id FROM role_assignment a JOIN school s "
        "ON s.organization_id=a.organization_id AND s.id=a.school_id "
        "WHERE a.organization_id=:org AND a.role_id=:role AND a.scope_type='SCHOOL' "
        "AND a.status='ACTIVE' AND a.starts_at<=UTC_TIMESTAMP(6) "
        "AND (a.ends_at IS NULL OR a.ends_at>UTC_TIMESTAMP(6)) AND s.status='ACTIVE' LIMIT 1"
    ), params).scalar()
    tenant_assignment = db.execute(text(
        "SELECT id FROM role_assignment WHERE organization_id=:org AND role_id=:role "
        "AND scope_type='TENANT' AND status='ACTIVE' "
        "AND (ends_at IS NULL OR ends_at>UTC_TIMESTAMP(6)) LIMIT 1"
    ), params).scalar()
    tenant_invite = db.execute(text(
        "SELECT id FROM user_invitation WHERE organization_id=:org AND role_id=:role "
        "AND scope_type='TENANT' AND status='PENDING' AND expires_at>UTC_TIMESTAMP(6) LIMIT 1"
    ), params).scalar()
    active_codes = set(db.execute(text(
        "SELECT p.code FROM role_permission rp JOIN permission p ON p.id=rp.permission_id "
        "WHERE rp.organization_id=:org AND rp.role_id=:role AND rp.grant_status='ACTIVE'"
    ), params).scalars())
    if not candidate or not current_school or tenant_assignment or tenant_invite or active_codes - SCHOOL_CODES:
        raise RuntimeError(f"Approved target {org}:{role} is not an eligible existing school-only administrator role.")


def _grant(db: Connection, org: int, role: int, permission_id: int, code: str) -> None:
    params = {"org": org, "role": role, "permission": permission_id, "code": code}
    current = db.execute(text(
        "SELECT id FROM role_permission WHERE organization_id=:org AND role_id=:role "
        "AND permission_id=:permission"
    ), params).scalar()
    if current is not None:
        return
    db.execute(text(
        "INSERT INTO role_permission (organization_id,role_id,permission_id,grant_status,row_version) "
        "VALUES (:org,:role,:permission,'ACTIVE',1)"
    ), params)
    db.execute(text(
        "INSERT INTO audit_event (organization_id,actor_type,action_code,subject_kind,"
        "subject_id,outcome,changes_json,correlation_id) VALUES "
        "(:org,'SYSTEM','role.permissions_changed','role',:role,'SUCCESS',"
        "JSON_OBJECT('added',JSON_ARRAY(:code),'migration','0022'),UUID())"
    ), params)


def apply_catalogue_and_grants(db: Connection, approved: set[tuple[int, int]]) -> None:
    """DML only. The caller owns a single transaction and an exclusive migration window."""
    # Acquire institution locks before reading roles/grants, consistent with application writers.
    db.execute(text("SELECT id FROM organization ORDER BY id FOR UPDATE")).all()
    for org, role in sorted(approved):
        _approved_role(db, org, role)

    assign_id = db.execute(text("SELECT id FROM permission WHERE code=:code"), {"code": ASSIGN}).scalar()
    if assign_id is None:
        raise RuntimeError("Expected role.assign at revision 0021.")
    invite_id = db.execute(text("SELECT id FROM permission WHERE code=:code"), {"code": INVITE}).scalar()
    if invite_id is None:
        db.execute(text(
            "INSERT INTO permission (code,resource,action,description) VALUES "
            "(:code,'membership','invite_school','Invite staff into an assigned school')"
        ), {"code": INVITE})
        invite_id = db.execute(text("SELECT id FROM permission WHERE code=:code"), {"code": INVITE}).scalar_one()

    protected = db.execute(text(
        "SELECT organization_id,id FROM role "
        "WHERE role_code='TENANT_SUPER_ADMIN' AND is_system_role=1 ORDER BY organization_id,id"
    )).all()
    for org, role in protected:
        _grant(db, org, role, invite_id, INVITE)
    for org, role in sorted(approved):
        _grant(db, org, role, invite_id, INVITE)
        _grant(db, org, role, assign_id, ASSIGN)


def upgrade() -> None:
    args = context.get_x_argument(as_dictionary=True)
    db = op.get_bind()
    versions = db.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
    if args.get("school_0022_unapplied") != "confirmed" or versions != ["0021"]:
        raise RuntimeError("Confirm all relevant environments are unapplied and this target is exactly 0021.")
    apply_catalogue_and_grants(db, _targets(args.get("school_admin_targets", "")))


def downgrade() -> None:
    raise RuntimeError(
        "0022 is forward-only. Restore the verified pre-migration backup or use an evidence-based corrective revision."
    )
