"""Disposable seed for SCH-FE-008-009-016 (School–Campus assignments).

Creates two synthetic Trusts. The first has two Schools and four Campuses: Main (School Alpha only), Shared
(Alpha and Beta), Beta Campus (Beta only) and an inactive one that is not assigned. Users: a Trust Super
Administrator, a Trust-wide campus viewer, a School Alpha principal, a School Alpha viewer, a user with no campus
permission, another Trust's administrator, and a user who is both Trust administrator and School Alpha principal.
Passwords come from E2E_WS_PASSWORD (never printed). Refuses to run
unless SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-assignments.py outside disposable environment.")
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
from app.organizations.models import Campus, School, SchoolCampusAssignment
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
        for key, name in (("T1", "Campus Trust One"), ("T2", "Campus Trust Two")):
            orgs[key] = create_organization(db, ctx, legal_name=name, display_name=name, timezone="Asia/Kolkata")
        schools = {}
        for key, code, name in (("A", "CM-A", "Campus School Alpha"), ("B", "CM-B", "Campus School Beta")):
            row = School(
                organization_id=orgs["T1"].id, organization_type="TRUST", school_code=code,
                legal_name=f"{name} (Legal Name)", display_name=name, status="ACTIVE",
                contact_email=f"{code.lower()}@school.example", contact_phone="+91 20 5550 0100",
                contact_address=f"{name} Road, Synthetic City",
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

        principal_a = make_role(orgs["T1"], "CM_PRINCIPAL_A", "Principal BR-A", DEFAULT_PRINCIPAL_PERMISSIONS, schools["A"])
        viewer = make_role(orgs["T1"], "CM_VIEWER", "Campus viewer", ["organization.view", "school.view", "campus.view"])
        school_view = make_role(orgs["T1"], "CM_SCHOOL_VIEW", "School campus viewer", ["organization.view", "school.view", "campus.view"], schools["A"])

        nobody = make_role(orgs["T1"], "CM_NOBODY", "Organization reader only", ["organization.view"])

        def user(username: str, first: str) -> UserAccount:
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
        assign(member(user("cmp.admin", "Admin"), orgs["T1"]), admin["T1"])
        assign(member(user("cmp.viewer", "Reader"), orgs["T1"]), viewer)
        assign(member(user("cmp.principala", "PrincipalA"), orgs["T1"]), principal_a, schools["A"])
        assign(member(user("cmp.schoolview", "SchoolView"), orgs["T1"]), school_view, schools["A"])
        assign(member(user("cmp.other", "Other"), orgs["T2"]), admin["T2"])
        assign(member(user("cmp.nobody", "Nobody"), orgs["T1"]), nobody)
        choice = member(user("cmp.choice", "Choice"), orgs["T1"])
        assign(choice, admin["T1"])
        assign(choice, principal_a, schools["A"])

        def campus(org, code, name, status="ACTIVE", city="Pune") -> Campus:
            row = Campus(organization_id=org.id, campus_code=code, name=name, status=status, address_json={"city": city})
            db.add(row)
            db.flush()
            return row

        main = campus(orgs["T1"], "MAIN", "Main Campus")
        shared = campus(orgs["T1"], "SHARED", "Shared Campus", city="Nashik")
        beta = campus(orgs["T1"], "BETA", "Beta Campus", city="Mumbai")
        campus(orgs["T1"], "SPARE", "Spare Campus", status="INACTIVE")
        campus(orgs["T2"], "OTHER", "Other Trust Campus")
        # History: School Alpha used Beta Campus during 2025 (ended), and a Main Campus assignment was cancelled.
        db.add(SchoolCampusAssignment(organization_id=orgs["T1"].id, school_id=schools["A"].id, campus_id=beta.id, starts_on=date(2025, 1, 1), ends_on=date(2025, 12, 31), status="ACTIVE"))
        db.add(SchoolCampusAssignment(organization_id=orgs["T1"].id, school_id=schools["A"].id, campus_id=main.id, starts_on=date(2026, 6, 1), status="CANCELLED"))
        for school_row, campus_row in ((schools["A"], main), (schools["A"], shared), (schools["B"], shared), (schools["B"], beta)):
            db.add(
                SchoolCampusAssignment(
                    organization_id=orgs["T1"].id, school_id=school_row.id, campus_id=campus_row.id,
                    starts_on=date(2026, 1, 1), status="ACTIVE",
                )
            )
        db.flush()
        db.commit()
        print(f"ASG_SEEDED T1={orgs['T1'].id} T2={orgs['T2'].id} A={schools['A'].id} B={schools['B'].id}")


if __name__ == "__main__":
    main()
