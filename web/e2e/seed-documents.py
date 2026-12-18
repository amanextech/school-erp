"""Disposable seed for TRUST-FE-017 (institutional documents) browser verification.

Creates two synthetic Trusts, a School, and users: a Trust Super Administrator, a view-only
legal reader, a School-only user, another Trust's administrator, and a Trust-plus-School user.
Passwords come from E2E_WS_PASSWORD (never printed). Refuses to run unless
SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-documents.py outside disposable environment.")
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
from app.documents.models import InstitutionalDocument, InstitutionalDocumentVersion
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
        for key, name in (("T1", "Doc Trust One"), ("T2", "Doc Trust Two")):
            orgs[key] = create_organization(
                db, ctx, legal_name=name, display_name=name, timezone="Asia/Kolkata"
            )
        school = School(
            organization_id=orgs["T1"].id, organization_type="TRUST", school_code="DC-A",
            legal_name="Doc School Alpha", display_name="Doc School Alpha", status="ACTIVE",
        )
        db.add(school)
        db.flush()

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

        principal = make_role(orgs["T1"], "DC_PRINCIPAL_A", "Principal DC-A", DEFAULT_PRINCIPAL_PERMISSIONS, school)
        viewer = make_role(orgs["T1"], "DC_VIEWER", "Document Viewer", ["organization.view", "trust_document.view"])
        manager = make_role(
            orgs["T1"], "DC_MANAGER", "Document Manager (no download)",
            ["organization.view", "trust_document.view", "trust_document.manage", "trust_governance.view"],
        )

        def user(username: str, first: str) -> UserAccount:
            account = UserAccount(
                username=username, login_email=None, first_name=first, last_name="Doc",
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
        assign(member(user("doc.admin", "Admin"), orgs["T1"]), admin["T1"])
        assign(member(user("doc.viewer", "Reader"), orgs["T1"]), viewer)
        assign(member(user("doc.manager", "Manager"), orgs["T1"]), manager)
        assign(member(user("doc.school", "Schooler"), orgs["T1"]), principal, school)
        assign(member(user("doc.other", "Other"), orgs["T2"]), admin["T2"])
        m = member(user("doc.choice", "Choice"), orgs["T1"])
        assign(m, admin["T1"])
        assign(m, principal, school)

        # Synthetic fixture for the "blocked from download" journey. The development scanner is a
        # stub that never rejects, so a version the scanner has REJECTED can only be established as
        # test data. No scanning or authorization code is bypassed: the server's own gate refuses it.
        doc = InstitutionalDocument(
            organization_id=orgs["T1"].id, scope_type="TENANT", school_id=None, category="GENERAL_INSTITUTIONAL",
            title="Quarantined synthetic sample", retention_classification="STANDARD_INSTITUTIONAL",
            current_version_number=1, verification_status="INSTITUTION_PROVIDED", status="ACTIVE",
        )
        db.add(doc)
        db.flush()
        ver = InstitutionalDocumentVersion(
            organization_id=orgs["T1"].id, document_id=doc.id, version_number=1,
            original_filename="quarantined.pdf", display_filename="quarantined.pdf",
            storage_key="seed-" + uuid.uuid4().hex, media_type="application/pdf", file_size_bytes=8,
            sha256_hex="0" * 64, scan_status="REJECTED", change_reason="Synthetic rejected fixture",
        )
        db.add(ver)
        db.flush()
        doc.current_version_id = ver.id
        db.commit()
        print(f"DOC_SEEDED T1={orgs['T1'].id} T2={orgs['T2'].id} SCHOOL={school.id}")


if __name__ == "__main__":
    main()
