"""Disposable seed for SCH-FE-021-022-029 (regulatory profile, affiliations, compliance documents).

Two synthetic Trusts: Trust One with Schools Alpha and Beta, Trust Two with one School. Users hold synthetic
custom School roles (no default bundle is changed): a full manager for Alpha, for Beta and for both, a viewer
and a person with no compliance permission for Alpha, and each Trust's Super Administrator. Passwords come from
E2E_WS_PASSWORD (never printed). Refuses to run unless SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-compliance.py outside disposable environment.")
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
from app.authz.permissions import SUPER_ADMIN_ROLE_CODE
from app.db.config import migrator_settings
from app.db.engine import create_database_engine
from app.documents.models import InstitutionalDocument
from app.organizations.models import School
from app.organizations.service import create_organization
from app.platform.models import PlatformOperator

BASE = ["organization.view", "school.view", "academic.view"]
MANAGE = BASE + [
    "membership.view",
    "school_regulatory.view", "school_regulatory.manage", "school_regulatory.verify",
    "document.view", "document.manage", "document.verify", "document.download",
    "document_requirement.manage",
]
VIEW = BASE + ["school_regulatory.view", "document.view"]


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
        missing = [code for code in MANAGE if code not in perm_ids]
        if missing:
            sys.exit(f"Unknown permissions: {missing}")
        db.commit()

        orgs = {
            key: create_organization(db, ctx, legal_name=name, display_name=name, timezone="Asia/Kolkata")
            for key, name in (("T1", "Compliance Trust One"), ("T2", "Compliance Trust Two"))
        }
        schools = {}
        for key, org, code, name in (
            ("A", "T1", "REG-A", "Reg School Alpha"),
            ("B", "T1", "REG-B", "Reg School Beta"),
            ("O", "T2", "REG-O", "Reg School Other"),
        ):
            row = School(
                organization_id=orgs[org].id, organization_type="TRUST", school_code=code,
                legal_name=f"{name} (Legal Name)", display_name=name, status="ACTIVE",
                contact_email=f"{code.lower()}@school.example",
            )
            db.add(row)
            db.flush()
            schools[key] = row

        def make_role(code: str, name: str, perms: list[str], school: School) -> Role:
            role = Role(
                organization_id=orgs["T1"].id, role_code=code, display_name=name,
                scope_type="SCHOOL", school_id=school.id,
            )
            db.add(role)
            db.flush()
            db.add_all(
                RolePermission(organization_id=orgs["T1"].id, role_id=role.id, permission_id=perm_ids[c])
                for c in perms
            )
            db.flush()
            return role

        def member(username: str, first: str, org: str) -> OrganizationMembership:
            account = UserAccount(
                username=username, login_email=None, first_name=first, last_name="Brand", account_status="ACTIVE",
            )
            db.add(account)
            db.flush()
            db.add(
                PasswordCredential(
                    user_id=account.id, password_hash=hash_password(PASSWORD),
                    algorithm="argon2id", password_updated_at=now,
                )
            )
            row = OrganizationMembership(
                organization_id=orgs[org].id, user_id=account.id, membership_status="ACTIVE", joined_at=now
            )
            db.add(row)
            db.flush()
            return row

        def assign(m: OrganizationMembership, role: Role, school: School | None = None) -> None:
            db.add(
                RoleAssignment(
                    organization_id=m.organization_id, membership_id=m.id, role_id=role.id,
                    scope_type="SCHOOL" if school else "TENANT", school_id=school.id if school else None,
                    starts_at=now - timedelta(minutes=5), status="ACTIVE",
                )
            )
            db.flush()

        manager_a = make_role("REG_MANAGER_A", "Compliance manager Alpha", MANAGE, schools["A"])
        manager_b = make_role("REG_MANAGER_B", "Compliance manager Beta", MANAGE, schools["B"])
        viewer_a = make_role("REG_VIEWER_A", "Compliance viewer Alpha", VIEW, schools["A"])
        plain_a = make_role("REG_PLAIN_A", "School reader Alpha", BASE, schools["A"])
        admin = {
            key: db.scalar(select(Role).where(Role.organization_id == org.id, Role.role_code == SUPER_ADMIN_ROLE_CODE))
            for key, org in orgs.items()
        }
        assign(member("reg.admin", "Admin", "T1"), admin["T1"])
        assign(member("reg.other", "Other", "T2"), admin["T2"])
        assign(member("reg.managera", "ManagerA", "T1"), manager_a, schools["A"])
        assign(member("reg.managerb", "ManagerB", "T1"), manager_b, schools["B"])
        assign(member("reg.viewera", "ViewerA", "T1"), viewer_a, schools["A"])
        assign(member("reg.plaina", "PlainA", "T1"), plain_a, schools["A"])
        dual = member("reg.dual", "Dual", "T1")
        assign(dual, manager_a, schools["A"])
        assign(dual, manager_b, schools["B"])
        # Trust documents have no verification action, so one already-reviewed record is seeded.
        db.add(
            InstitutionalDocument(
                organization_id=orgs["T1"].id, scope_type="TENANT", category="TRUST_DEED",
                title="Reviewed trust deed", current_version_number=0,
                verification_status="INTERNALLY_REVIEWED", status="ACTIVE",
            )
        )
        db.commit()
        print(f"REG_SEEDED T1={orgs['T1'].id} T2={orgs['T2'].id} A={schools['A'].id} B={schools['B'].id} O={schools['O'].id}")


if __name__ == "__main__":
    main()
