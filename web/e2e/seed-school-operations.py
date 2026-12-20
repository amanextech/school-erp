"""Disposable seed for SCH-FE-031-034-032 (Numbering, Bulk Master Data, Academic Rollover).

Two synthetic Trusts: Trust One with Schools Alpha and Beta (Alpha has an active academic
configuration + academic year for rollover preview/execution), Trust Two with School Other.
Passwords come from E2E_WS_PASSWORD (never printed). Refuses to run unless SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-school-operations.py outside disposable environment.")
PASSWORD = os.environ.get("E2E_WS_PASSWORD", "")
if len(PASSWORD) < 16:
    sys.exit("E2E_WS_PASSWORD (16+ characters) is required.")

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academics.models import AcademicClass, AcademicLevel, AcademicYear, SchoolAcademicConfig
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
from app.organizations.models import School
from app.organizations.service import create_organization
from app.platform.models import PlatformOperator

BASE = ["organization.view", "school.view", "academic.view", "campus.view", "numbering.view"]
MANAGE = BASE + [
    "numbering.manage",
    "academic.manage",
    "academic_calendar.manage",
    "campus.manage",
]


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
            for key, name in (("T1", "Ops Trust One"), ("T2", "Ops Trust Two"))
        }
        schools = {}
        for key, org, code, name in (
            ("A", "T1", "OPS-A", "Ops School Alpha"),
            ("B", "T1", "OPS-B", "Ops School Beta"),
            ("O", "T2", "OPS-O", "Ops School Other"),
        ):
            row = School(
                organization_id=orgs[org].id, organization_type="TRUST", school_code=code,
                legal_name=f"{name} (Legal Name)", display_name=name, status="ACTIVE",
                contact_email=f"{code.lower()}@school.example",
            )
            db.add(row)
            db.flush()
            schools[key] = row

        # Seed one academic config, level, class and active academic year in School Alpha.
        cfg = SchoolAcademicConfig(
            organization_id=orgs["T1"].id,
            school_id=schools["A"].id,
            config_code="CFG-2026",
            name="Configuration 2026-27",
            effective_from=date(2026, 4, 1),
            status="ACTIVE",
        )
        db.add(cfg)
        db.flush()
        lvl = AcademicLevel(
            organization_id=orgs["T1"].id,
            school_id=schools["A"].id,
            config_id=cfg.id,
            level_code="PRI",
            name="Primary",
            display_order=1,
            status="ACTIVE",
        )
        db.add(lvl)
        db.flush()
        db.add(
            AcademicClass(
                organization_id=orgs["T1"].id,
                school_id=schools["A"].id,
                config_id=cfg.id,
                level_id=lvl.id,
                class_code="G1",
                name="Grade 1",
                display_order=1,
                status="ACTIVE",
            )
        )
        db.add(
            AcademicYear(
                organization_id=orgs["T1"].id,
                school_id=schools["A"].id,
                academic_config_id=cfg.id,
                year_code="2026-27",
                name="AY 2026-27",
                starts_on=date(2026, 4, 1),
                ends_on=date(2027, 3, 31),
                status="ACTIVE",
            )
        )
        db.flush()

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
                username=username, login_email=None, first_name=first, last_name="Ops", account_status="ACTIVE",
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

        manager_a = make_role("OPS_MANAGER_A", "Ops manager Alpha", MANAGE, schools["A"])
        viewer_a = make_role("OPS_VIEWER_A", "Ops viewer Alpha", BASE, schools["A"])
        admin = {
            key: db.scalar(select(Role).where(Role.organization_id == org.id, Role.role_code == SUPER_ADMIN_ROLE_CODE))
            for key, org in orgs.items()
        }
        assign(member("ops.admin", "Admin", "T1"), admin["T1"])
        assign(member("ops.other", "Other", "T2"), admin["T2"])
        assign(member("ops.managera", "ManagerA", "T1"), manager_a, schools["A"])
        assign(member("ops.viewera", "ViewerA", "T1"), viewer_a, schools["A"])
        db.commit()
        print(f"OPS_SEEDED T1={orgs['T1'].id} T2={orgs['T2'].id} A={schools['A'].id} B={schools['B'].id} O={schools['O'].id}")


if __name__ == "__main__":
    main()
