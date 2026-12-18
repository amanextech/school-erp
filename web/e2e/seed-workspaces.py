"""Disposable seed for FE-WORKSPACE-001 browser verification.

Creates synthetic institutional users covering every workspace-entry shape: one Trust, one
School, several Schools, Trust plus School, and Schools in two organizations. Passwords come
from the E2E_WS_PASSWORD environment variable (never printed). Refuses to run unless
SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-workspaces.py outside disposable environment.")
PASSWORD = os.environ.get("E2E_WS_PASSWORD", "")
if len(PASSWORD) < 16:
    sys.exit("E2E_WS_PASSWORD (16+ characters) is required.")

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.authn.models import PasswordCredential
from app.authn.passwords import hash_password
from app.authz.context import PlatformContext
from app.authz.models import (
    OrganizationMembership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
)
from app.authz.permissions import DEFAULT_PRINCIPAL_PERMISSIONS, SUPER_ADMIN_ROLE_CODE
from app.db.config import migrator_settings
from app.db.engine import create_database_engine
from app.organizations.models import School
from app.organizations.service import create_organization
from app.platform.models import PlatformOperator


def main() -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    engine = create_database_engine(migrator_settings())
    with Session(engine, expire_on_commit=False) as db:
        owner = db.scalar(select(PlatformOperator).limit(1))
        if owner is None:
            sys.exit("Bootstrapped Platform Owner not found.")
        owner_user = db.get(UserAccount, owner.user_id)
        if owner_user is not None and owner_user.email_verified_at is None:
            owner_user.email_verified_at = now
        ctx = PlatformContext(actor_user_id=owner.user_id, correlation_id=str(uuid.uuid4()))
        perm_ids = dict(db.execute(select(Permission.code, Permission.id)).all())
        db.commit()  # service calls need a session with no open transaction

        orgs = {}
        schools = {}
        for key, name in (("T1", "Workspace Trust One"), ("T2", "Workspace Trust Two")):
            orgs[key] = create_organization(
                db, ctx, legal_name=name, display_name=name, timezone="Asia/Kolkata"
            )
        for okey, code, name in (
            ("T1", "WS-A", "Workspace School Alpha"),
            ("T1", "WS-B", "Workspace School Beta"),
            ("T2", "WS-C", "Workspace School Gamma"),
        ):
            org = orgs[okey]
            school = School(
                organization_id=org.id,
                organization_type="TRUST",
                school_code=code,
                legal_name=name,
                display_name=name,
                status="ACTIVE",
            )
            db.add(school)
            db.flush()
            schools[code] = school

        def school_role(school: School) -> Role:
            role = Role(
                organization_id=school.organization_id,
                role_code=f"WS_PRINCIPAL_{school.school_code}".replace("-", "_"),
                display_name=f"Principal {school.school_code}",
                scope_type="SCHOOL",
                school_id=school.id,
            )
            db.add(role)
            db.flush()
            db.add_all(
                RolePermission(
                    organization_id=school.organization_id,
                    role_id=role.id,
                    permission_id=perm_ids[code],
                )
                for code in DEFAULT_PRINCIPAL_PERMISSIONS
                if code in perm_ids
            )
            db.flush()
            return role

        roles = {code: school_role(s) for code, s in schools.items()}

        def user(username: str, first: str) -> UserAccount:
            account = UserAccount(
                username=username,
                login_email=None,
                first_name=first,
                last_name="Workspace",
                account_status="ACTIVE",
            )
            db.add(account)
            db.flush()
            db.add(
                PasswordCredential(
                    user_id=account.id,
                    password_hash=hash_password(PASSWORD),
                    algorithm="argon2id",
                    password_updated_at=now,
                )
            )
            db.flush()
            return account

        def member(account: UserAccount, org) -> OrganizationMembership:
            row = db.scalar(
                select(OrganizationMembership).where(
                    OrganizationMembership.organization_id == org.id,
                    OrganizationMembership.user_id == account.id,
                )
            )
            if row is None:
                row = OrganizationMembership(
                    organization_id=org.id,
                    user_id=account.id,
                    membership_status="ACTIVE",
                    joined_at=now,
                )
                db.add(row)
                db.flush()
            return row

        def assign(m: OrganizationMembership, role: Role, school: School | None) -> None:
            db.add(
                RoleAssignment(
                    organization_id=m.organization_id,
                    membership_id=m.id,
                    role_id=role.id,
                    scope_type="SCHOOL" if school else "TENANT",
                    school_id=school.id if school else None,
                    starts_at=now - timedelta(minutes=5),
                    status="ACTIVE",
                )
            )
            db.flush()

        admin_role = {
            k: db.scalar(
                select(Role).where(
                    Role.organization_id == o.id, Role.role_code == SUPER_ADMIN_ROLE_CODE
                )
            )
            for k, o in orgs.items()
        }

        # Trust only (one workspace: TRUST).
        u = user("ws.trust", "Trusty")
        assign(member(u, orgs["T1"]), admin_role["T1"], None)
        # One School (DIRECT_SCHOOL).
        u = user("ws.school", "Solo")
        assign(member(u, orgs["T1"]), roles["WS-A"], schools["WS-A"])
        # Two Schools in one Trust (SCHOOL_PICKER).
        u = user("ws.multi", "Multi")
        m = member(u, orgs["T1"])
        assign(m, roles["WS-A"], schools["WS-A"])
        assign(m, roles["WS-B"], schools["WS-B"])
        # Trust plus a School (CHOICE).
        u = user("ws.choice", "Choice")
        m = member(u, orgs["T1"])
        assign(m, admin_role["T1"], None)
        assign(m, roles["WS-A"], schools["WS-A"])
        # Schools in two organizations.
        u = user("ws.cross", "Cross")
        assign(member(u, orgs["T1"]), roles["WS-A"], schools["WS-A"])
        assign(member(u, orgs["T2"]), roles["WS-C"], schools["WS-C"])
        # An active account with no institutional access.
        user("ws.none", "Nobody")
        db.commit()

        ids = {k: o.id for k, o in orgs.items()} | {c: s.id for c, s in schools.items()}
        print("WS_SEEDED " + " ".join(f"{k}={v}" for k, v in ids.items()))


if __name__ == "__main__":
    main()
