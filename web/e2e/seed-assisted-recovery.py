"""Disposable seed for the AUTH-PASS-002 assisted-recovery journey (AUTH-034).

One synthetic Trust and school: two Trust Super Admins, one ordinary staff member with no
verified email, and one Super Admin with no verified email (needs a Platform approval).
Refuses to run unless SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-assisted-recovery.py outside a disposable environment.")
# The same value e2e/support.ts derives; never printed.
PASSWORD = f"Synthetic E2E passphrase {os.environ['SCHOOL_ERP_DISPOSABLE_RUN_ID']}"

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.authn.models import PasswordCredential
from app.authn.maintenance import run_maintenance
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


def main() -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    with Session(create_database_engine(migrator_settings()), expire_on_commit=False) as db:
        owner = db.scalar(select(PlatformOperator).limit(1))
        db.get(UserAccount, owner.user_id).email_verified_at = now
        context = PlatformContext(actor_user_id=owner.user_id, correlation_id=str(uuid.uuid4()))
        db.commit()
        trust = create_organization(
            db, context, legal_name="Recovery Trust", display_name="Recovery Trust",
            timezone="Asia/Kolkata",
        )
        school = School(
            organization_id=trust.id, organization_type="TRUST", school_code="REC-A",
            legal_name="Recovery School", display_name="Recovery School", status="ACTIVE",
        )
        db.add(school)
        db.flush()
        staff_role = Role(
            organization_id=trust.id, role_code="REC_STAFF", display_name="Recovery staff",
            description="Synthetic", is_system_role=False, scope_type="SCHOOL",
            school_id=school.id, status="ACTIVE",
        )
        db.add(staff_role)
        db.flush()
        view = db.scalar(select(Permission.id).where(Permission.code == "school.view"))
        db.add(RolePermission(organization_id=trust.id, role_id=staff_role.id,
                              permission_id=view, grant_status="ACTIVE"))
        head_role = Role(
            organization_id=trust.id, role_code="REC_HEAD", display_name="Recovery head",
            description="Synthetic", is_system_role=False, scope_type="SCHOOL",
            school_id=school.id, status="ACTIVE",
        )
        db.add(head_role)
        db.flush()
        for code in ("school.view", "organization.view", "membership.view", "account_recovery.manage"):
            db.add(RolePermission(
                organization_id=trust.id, role_id=head_role.id, grant_status="ACTIVE",
                permission_id=db.scalar(select(Permission.id).where(Permission.code == code)),
            ))
        super_role = db.scalar(select(Role).where(
            Role.organization_id == trust.id, Role.role_code == SUPER_ADMIN_ROLE_CODE))

        people = [
            ("rec.admin1", "Asha", True, super_role, "TENANT", None),
            ("rec.admin2", "Binod", True, super_role, "TENANT", None),
            ("rec.staff", "Chitra", False, staff_role, "SCHOOL", school.id),
            ("rec.head", "Esha", True, head_role, "SCHOOL", school.id),
            ("rec.lead", "Devan", False, super_role, "TENANT", None),
            # auth-pass-003.spec.ts only. assisted-recovery.spec.ts changes the passwords of the
            # accounts it recovers, so no other spec may sign in with them.
            ("rec.observer", "Farah", False, staff_role, "SCHOOL", school.id),
        ]
        for username, first, verified, role, scope, school_id in people:
            user = UserAccount(
                username=username, login_email=f"{username}@synthetic.example",
                email_verified_at=now if verified else None, first_name=first,
                last_name="Rao", account_status="ACTIVE",
            )
            db.add(user)
            db.flush()
            db.add(PasswordCredential(user_id=user.id, password_hash=hash_password(PASSWORD),
                                      algorithm="argon2id", password_updated_at=now))
            member = OrganizationMembership(
                organization_id=trust.id, user_id=user.id, membership_status="ACTIVE",
                joined_at=now,
            )
            db.add(member)
            db.flush()
            db.add(RoleAssignment(
                organization_id=trust.id, membership_id=member.id, role_id=role.id,
                scope_type=scope, school_id=school_id, status="ACTIVE", starts_at=now,
            ))
        db.commit()
        # One real recorded run, so the maintenance view has something to show.
        run_maintenance(db)
        db.commit()
    print("assisted-recovery seed complete")


if __name__ == "__main__":
    main()
