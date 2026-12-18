"""Disposable seed for TRUST-ACCEPTANCE-001 (consolidated Trust Foundation journey).

Creates two synthetic Trusts and, in the first, two Schools. School Alpha has no branding of its own (it inherits
the Trust's); School Beta has its own ACTIVE branding (it takes precedence). Users: a Trust Super
Administrator, a view-only branding reader, a School-only principal, a user with only the School branding
permission, and another Trust's administrator. Passwords come from E2E_WS_PASSWORD (never printed). Refuses to run
unless SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-acceptance.py outside disposable environment.")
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
from app.branding.models import InstitutionalBrandingProfile
from app.documents.models import InstitutionalDocument, InstitutionalDocumentVersion  # noqa: F401 (mapper registry)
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
        db.commit()

        orgs = {}
        for key, name in (("T1", "Accept Trust One"), ("T2", "Accept Trust Two")):
            orgs[key] = create_organization(db, ctx, legal_name=name, display_name=name, timezone="Asia/Kolkata")
        schools = {}
        for key, code, name in (("A", "AC-A", "Accept School Alpha"), ("B", "AC-B", "Accept School Beta")):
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

        principal_a = make_role(orgs["T1"], "AC_PRINCIPAL_A", "Principal BR-A", DEFAULT_PRINCIPAL_PERMISSIONS, schools["A"])
        school_brand = make_role(
            orgs["T1"], "AC_SCHOOL_BRAND", "School branding reader", ["organization.view", "branding.view"], schools["A"]
        )
        viewer = make_role(orgs["T1"], "AC_VIEWER", "Branding Viewer", ["organization.view", "school.view", "trust_legal.view", "trust_governance.view", "trust_document.view", "trust_template.view", "trust_branding.view"])

        nobody = make_role(orgs["T1"], "AC_NOBODY", "Organization reader only", ["organization.view"])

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
        assign(member(user("acc.admin", "Admin"), orgs["T1"]), admin["T1"])
        assign(member(user("acc.viewer", "Reader"), orgs["T1"]), viewer)
        assign(member(user("acc.principala", "PrincipalA"), orgs["T1"]), principal_a, schools["A"])
        assign(member(user("acc.schoolbrand", "SchoolBrand"), orgs["T1"]), school_brand, schools["A"])
        assign(member(user("acc.other", "Other"), orgs["T2"]), admin["T2"])
        assign(member(user("acc.nobody", "Nobody"), orgs["T1"]), nobody)
        choice = member(user("acc.choice", "Choice"), orgs["T1"])
        assign(choice, admin["T1"])
        assign(choice, principal_a, schools["A"])

        # School Beta's own presentation branding, effective for the whole test period: it must win over the Trust's.
        db.add(
            InstitutionalBrandingProfile(
                organization_id=orgs["T1"].id, scope_type="SCHOOL", school_id=schools["B"].id, version_number=1,
                profile_name="Beta own identity", tagline="Beta's own tagline", primary_color_hex="#AA3300",
                effective_from=date(2026, 1, 1), status="ACTIVE", change_reason="Synthetic School branding for the browser run.",
                allow_school_override=True,
            )
        )
        db.commit()
        print(f"ACC_SEEDED T1={orgs['T1'].id} T2={orgs['T2'].id} A={schools['A'].id} B={schools['B'].id}")


if __name__ == "__main__":
    main()
