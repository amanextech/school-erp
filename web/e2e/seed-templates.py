"""Disposable seed for TRUST-FE-018 (master templates) browser verification.

Creates two synthetic Trusts, a School, and users: a Trust Super Administrator, a view-only
legal reader, a School-only user, another Trust's administrator, and a Trust-plus-School user.
Passwords come from E2E_WS_PASSWORD (never printed). Refuses to run unless
SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-templates.py outside disposable environment.")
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
from app.academics.extended_models import AcademicSubject
from app.academics.models import (  # noqa: F401 (AcademicDepartment: mapper registry)
    AcademicClass,
    AcademicDepartment,
    AcademicLevel,
    SchoolAcademicConfig,
)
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
        db.commit()

        orgs = {}
        for key, name in (("T1", "Tpl Trust One"), ("T2", "Tpl Trust Two")):
            orgs[key] = create_organization(
                db, ctx, legal_name=name, display_name=name, timezone="Asia/Kolkata"
            )
        schools = {}
        for key, code, name in (("A", "TP-A", "Tpl School Alpha"), ("B", "TP-B", "Tpl School Beta")):
            row = School(
                organization_id=orgs["T1"].id, organization_type="TRUST", school_code=code,
                legal_name=name, display_name=name, status="ACTIVE",
            )
            db.add(row)
            db.flush()
            schools[key] = row

        def make_role(org, code, name, perms, school_row=None) -> Role:
            role = Role(
                organization_id=org.id, role_code=code, display_name=name,
                **({"scope_type": "SCHOOL", "school_id": school_row.id} if school_row else {}),
            )
            db.add(role)
            db.flush()
            db.add_all(
                RolePermission(organization_id=org.id, role_id=role.id, permission_id=perm_ids[c])
                for c in perms
                if c in perm_ids
            )
            db.flush()
            return role

        principal_a = make_role(orgs["T1"], "TP_PRINCIPAL_A", "Principal TP-A", DEFAULT_PRINCIPAL_PERMISSIONS, schools["A"])
        principal_b = make_role(orgs["T1"], "TP_PRINCIPAL_B", "Principal TP-B", DEFAULT_PRINCIPAL_PERMISSIONS, schools["B"])
        reader_b = make_role(orgs["T1"], "TP_READER_B", "Academic reader TP-B", ["organization.view", "academic.view"], schools["B"])
        viewer = make_role(orgs["T1"], "TP_VIEWER", "Template Viewer", ["organization.view", "trust_template.view"])

        def user(username: str, first: str) -> UserAccount:
            account = UserAccount(
                username=username, login_email=None, first_name=first, last_name="Tpl",
                account_status="ACTIVE",
            )
            db.add(account)
            db.flush()
            db.add(
                PasswordCredential(
                    user_id=account.id, password_hash=hash_password(PASSWORD),
                    algorithm="argon2id", password_updated_at=now,
                )
            )
            db.flush()
            return account

        def member(account: UserAccount, org) -> OrganizationMembership:
            row = OrganizationMembership(
                organization_id=org.id, user_id=account.id, membership_status="ACTIVE", joined_at=now
            )
            db.add(row)
            db.flush()
            return row

        def assign(m: OrganizationMembership, role: Role, school_row: School | None = None) -> None:
            db.add(
                RoleAssignment(
                    organization_id=m.organization_id, membership_id=m.id, role_id=role.id,
                    scope_type="SCHOOL" if school_row else "TENANT",
                    school_id=school_row.id if school_row else None,
                    starts_at=now - timedelta(minutes=5), status="ACTIVE",
                )
            )
            db.flush()

        admin = {
            k: db.scalar(
                select(Role).where(Role.organization_id == o.id, Role.role_code == SUPER_ADMIN_ROLE_CODE)
            )
            for k, o in orgs.items()
        }
        assign(member(user("tpl.admin", "Admin"), orgs["T1"]), admin["T1"])
        assign(member(user("tpl.viewer", "Reader"), orgs["T1"]), viewer)
        assign(member(user("tpl.principala", "PrincipalA"), orgs["T1"]), principal_a, schools["A"])
        assign(member(user("tpl.principalb", "PrincipalB"), orgs["T1"]), principal_b, schools["B"])
        assign(member(user("tpl.readerb", "ReaderB"), orgs["T1"]), reader_b, schools["B"])
        assign(member(user("tpl.other", "Other"), orgs["T2"]), admin["T2"])
        m = member(user("tpl.choice", "Choice"), orgs["T1"])
        assign(m, admin["T1"])
        assign(m, principal_a, schools["A"])

        # School A already holds a subject with the code MATH under a different name. Adopting a
        # template that defines MATH as "Mathematics" must therefore be refused by the server.
        db.add(
            AcademicSubject(
                organization_id=orgs["T1"].id, school_id=schools["A"].id, subject_code="MATH",
                name="Maths (local)", category="CORE", status="ACTIVE",
            )
        )
        # School Beta owns a small, synthetic academic configuration that a Trust template can be
        # snapshotted from (SCHOOL_SNAPSHOT). Test data only; School Alpha deliberately has none.
        cfg = SchoolAcademicConfig(
            organization_id=orgs["T1"].id, school_id=schools["B"].id, config_code="BETA-CFG",
            name="Beta school structure", version_number=1, status="ACTIVE", effective_from=date(2026, 4, 1),
        )
        db.add(cfg)
        db.flush()
        lvl = AcademicLevel(
            organization_id=orgs["T1"].id, school_id=schools["B"].id, config_id=cfg.id,
            level_code="PRIMARY", name="Primary", display_order=1, status="ACTIVE",
        )
        db.add(lvl)
        db.flush()
        db.add(
            AcademicClass(
                organization_id=orgs["T1"].id, school_id=schools["B"].id, config_id=cfg.id, level_id=lvl.id,
                class_code="SNAP-C1", name="Snapshot Class One", display_order=1, status="ACTIVE",
            )
        )
        db.commit()
        print(f"TPL_SEEDED T1={orgs['T1'].id} T2={orgs['T2'].id} A={schools['A'].id} B={schools['B'].id}")


if __name__ == "__main__":
    main()
