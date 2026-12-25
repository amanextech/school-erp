"""Disposable seed for RBAC-FE-BATCH-001 browser verification.

Runs the RBAC-FE-001-R1 seed (two synthetic Trusts and their users), then adds:
- rbac.principal  -> governing Principal of School Alpha (SCHOOL_PRINCIPAL permissions)
- a second Trust Audit Viewer holder, and a numbering role held by the same person
- one mandatory and one advisory separation-of-duties rule for Trust One

Synthetic data only; refuses to run outside a disposable environment.
"""

from __future__ import annotations

import os
import runpy
import sys
from datetime import UTC, datetime
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-rbac-fe-batch-001.py outside disposable environment.")

runpy.run_path(str(Path(__file__).with_name("seed-rbac-fe-001.py")))["main"]()

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.authn.models import PasswordCredential  # noqa: E402
from app.authn.passwords import hash_password  # noqa: E402
from app.authz.models import (  # noqa: E402
    OrganizationMembership,
    Permission,
    RbacSodRule,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
)
from app.authz.permissions import DEFAULT_PRINCIPAL_PERMISSIONS  # noqa: E402
from app.db.config import migrator_settings  # noqa: E402
from app.db.engine import create_database_engine  # noqa: E402
from app.organizations.models import School  # noqa: E402


def main() -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    engine = create_database_engine(migrator_settings())
    with Session(engine) as db:
        school = db.scalar(select(School).where(School.school_code == "RBAC-A"))
        org = school.organization_id
        ids = dict(db.execute(select(Permission.code, Permission.id)).all())

        def role(code: str, name: str, permissions, **extra) -> Role:
            item = Role(
                organization_id=org,
                role_code=code,
                display_name=name,
                description=f"Synthetic {name}",
                is_system_role=False,
                status="ACTIVE",
                **extra,
            )
            db.add(item)
            db.flush()
            db.add_all(
                RolePermission(organization_id=org, role_id=item.id, permission_id=ids[c], grant_status="ACTIVE")
                for c in permissions
            )
            return item

        def assign(membership_id: int, role_id: int, **extra) -> None:
            db.add(
                RoleAssignment(
                    organization_id=org,
                    membership_id=membership_id,
                    role_id=role_id,
                    status="ACTIVE",
                    starts_at=now,
                    **extra,
                )
            )

        user = UserAccount(
            username="rbac.principal",
            login_email="rbac.principal@synthetic.example",
            email_verified_at=now,
            first_name="Priya",
            last_name="Principal",
            account_status="ACTIVE",
        )
        db.add(user)
        db.flush()
        db.add(
            PasswordCredential(
                user_id=user.id,
                password_hash=hash_password(os.environ["E2E_RBAC_PASSWORD"]),
                algorithm="argon2id",
                password_updated_at=now,
            )
        )
        member = OrganizationMembership(organization_id=org, user_id=user.id, membership_status="ACTIVE", joined_at=now)
        db.add(member)
        db.flush()

        principal = role(
            "SCHOOL_A_PRINCIPAL",
            "School Alpha Principal",
            DEFAULT_PRINCIPAL_PERMISSIONS,
            scope_type="SCHOOL",
            school_id=school.id,
            template_code="SCHOOL_PRINCIPAL",
            source_template_version=2,
        )
        assign(member.id, principal.id, scope_type="SCHOOL", school_id=school.id, is_governing_principal=True)

        staff = db.scalar(
            select(OrganizationMembership.id)
            .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
            .where(OrganizationMembership.organization_id == org, UserAccount.username == "rbac.staff1")
        )
        audit_viewer = db.scalar(select(Role).where(Role.organization_id == org, Role.role_code == "TRUST_AUDIT_VIEW"))
        assign(staff, audit_viewer.id, scope_type="TENANT")
        numbering = role("NUMBERING_CLERK", "Numbering Clerk", ["numbering.view", "numbering.manage"], scope_type="TENANT")
        assign(staff, numbering.id, scope_type="TENANT")

        for code, name, a, b, severity in (
            ("DOC_NUMBERING", "Documents and numbering", "document.view", "numbering.manage", "MANDATORY"),
            ("STAFF_AUDIT", "Staff list and audit history", "membership.view", "audit.view", "ADVISORY"),
        ):
            db.add(
                RbacSodRule(
                    organization_id=org,
                    rule_code=code,
                    display_name=name,
                    description=f"Synthetic rule: {name}",
                    permission_a_code=a,
                    permission_b_code=b,
                    severity=severity,
                    status="ACTIVE",
                )
            )
        db.commit()
        print("SEEDED RBAC-FE-BATCH-001")


main()
