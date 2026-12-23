"""Disposable seed for RBAC-FE-001-R1 browser verification (all 14 journeys).

Creates synthetic institutions and users in an isolated disposable database ONLY:
- Trust 1 ("RBAC Trust One") with School Alpha (RBAC-A) and School Beta (RBAC-B)
- Trust 2 ("RBAC Trust Two") with School Gamma (RBAC-C)
- Users (all sharing E2E_RBAC_PASSWORD, never printed):
  - rbac.trust1   -> Trust Super Admin (Trust 1)
  - rbac.trust2   -> Trust Super Admin (Trust 2)
  - rbac.school_a -> School-scoped admin (School Alpha, role.view/manage/assign, membership.view, school.view, organization.view, student.view)
  - rbac.school_b -> School-scoped admin (School Beta)
  - rbac.staff1   -> Ordinary staff member (School Alpha, organization.view, school.view, student.view)
  - rbac.staff2   -> Ordinary staff member (School Alpha, organization.view, school.view)
- Active SCHOOL-scoped STUDENT_MANAGEMENT entitlement on School Alpha only (none on School Beta / Trust 2).

Refuses to run unless SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-rbac-fe-001.py outside disposable environment.")
PASSWORD = os.environ.get("E2E_RBAC_PASSWORD", "")
if len(PASSWORD) < 16:
    sys.exit("E2E_RBAC_PASSWORD (16+ characters) is required.")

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
from app.entitlements.models import ModuleCatalogue, OrganizationModuleEntitlement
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

        t1 = create_organization(db, ctx, legal_name="RBAC Trust One", display_name="RBAC Trust One", timezone="Asia/Kolkata")
        t2 = create_organization(db, ctx, legal_name="RBAC Trust Two", display_name="RBAC Trust Two", timezone="Asia/Kolkata")

        def make_school(org_id: int, code: str, name: str) -> School:
            s = School(
                organization_id=org_id,
                organization_type="TRUST",
                school_code=code,
                legal_name=name,
                display_name=name,
                status="ACTIVE",
            )
            db.add(s)
            db.flush()
            return s

        school_a = make_school(t1.id, "RBAC-A", "RBAC School Alpha")
        school_b = make_school(t1.id, "RBAC-B", "RBAC School Beta")
        make_school(t2.id, "RBAC-C", "RBAC School Gamma")

        def make_user(username: str, email: str, first: str, last: str) -> UserAccount:
            u = UserAccount(
                username=username,
                login_email=email,
                email_verified_at=now,
                first_name=first,
                last_name=last,
                account_status="ACTIVE",
            )
            db.add(u)
            db.flush()
            db.add(PasswordCredential(user_id=u.id, password_hash=hash_password(PASSWORD), algorithm="argon2id", password_updated_at=now))
            db.flush()
            return u

        def make_member(org_id: int, user_id: int) -> OrganizationMembership:
            m = OrganizationMembership(
                organization_id=org_id,
                user_id=user_id,
                membership_status="ACTIVE",
                joined_at=now,
            )
            db.add(m)
            db.flush()
            return m

        def make_role(org_id: int, code: str, name: str, perms: list[str], *, scope: str = "TENANT", school_id: int | None = None) -> Role:
            r = Role(
                organization_id=org_id,
                role_code=code,
                display_name=name,
                description=f"Synthetic {name}",
                is_system_role=False,
                scope_type=scope,
                school_id=school_id,
                status="ACTIVE",
            )
            db.add(r)
            db.flush()
            for p in perms:
                pid = perm_ids.get(p)
                if pid is not None:
                    db.add(RolePermission(organization_id=org_id, role_id=r.id, permission_id=pid, grant_status="ACTIVE"))
            db.flush()
            return r

        def assign(org_id: int, m_id: int, r_id: int, *, scope: str = "TENANT", school_id: int | None = None) -> RoleAssignment:
            a = RoleAssignment(
                organization_id=org_id,
                membership_id=m_id,
                role_id=r_id,
                scope_type=scope,
                school_id=school_id,
                status="ACTIVE",
                starts_at=now,
            )
            db.add(a)
            db.flush()
            return a

        super_t1 = db.scalar(select(Role).where(Role.organization_id == t1.id, Role.role_code == SUPER_ADMIN_ROLE_CODE))
        super_t2 = db.scalar(select(Role).where(Role.organization_id == t2.id, Role.role_code == SUPER_ADMIN_ROLE_CODE))

        u_t1 = make_user("rbac.trust1", "rbac.trust1@synthetic.example", "TrustOne", "Admin")
        u_t2 = make_user("rbac.trust2", "rbac.trust2@synthetic.example", "TrustTwo", "Admin")
        u_sa = make_user("rbac.school_a", "rbac.school_a@synthetic.example", "SchoolA", "Admin")
        u_sb = make_user("rbac.school_b", "rbac.school_b@synthetic.example", "SchoolB", "Admin")
        u_s1 = make_user("rbac.staff1", "rbac.staff1@synthetic.example", "Staff", "One")
        u_s2 = make_user("rbac.staff2", "rbac.staff2@synthetic.example", "Staff", "Two")

        m_t1 = make_member(t1.id, u_t1.id)
        m_t2 = make_member(t2.id, u_t2.id)
        m_sa = make_member(t1.id, u_sa.id)
        m_sb = make_member(t1.id, u_sb.id)
        m_s1 = make_member(t1.id, u_s1.id)
        m_s2 = make_member(t1.id, u_s2.id)

        assign(t1.id, m_t1.id, super_t1.id, scope="TENANT")
        assign(t2.id, m_t2.id, super_t2.id, scope="TENANT")

        sa_role = make_role(
            t1.id,
            "SCHOOL_A_ADMIN",
            "School Alpha Access Admin",
            ["organization.view", "school.view", "membership.view", "role.view", "role.manage", "role.assign", "student.view", "student.manage"],
            scope="SCHOOL",
            school_id=school_a.id,
        )
        sb_role = make_role(
            t1.id,
            "SCHOOL_B_ADMIN",
            "School Beta Access Admin",
            ["organization.view", "school.view", "membership.view", "role.view", "role.manage", "role.assign", "student.view"],
            scope="SCHOOL",
            school_id=school_b.id,
        )
        assign(t1.id, m_sa.id, sa_role.id, scope="SCHOOL", school_id=school_a.id)
        assign(t1.id, m_sb.id, sb_role.id, scope="SCHOOL", school_id=school_b.id)

        viewer_role = make_role(
            t1.id,
            "SCHOOL_A_VIEWER",
            "School Alpha Viewer",
            ["organization.view", "school.view", "student.view"],
            scope="SCHOOL",
            school_id=school_a.id,
        )
        helper_role = make_role(
            t1.id,
            "SCHOOL_A_HELPER",
            "School Alpha Helper",
            ["organization.view", "school.view", "student.manage"],
            scope="SCHOOL",
            school_id=school_a.id,
        )
        trust_custom = make_role(
            t1.id,
            "TRUST_AUDIT_VIEW",
            "Trust Audit Viewer",
            ["organization.view", "role.view", "audit.view"],
            scope="TENANT",
        )
        assign(t1.id, m_s1.id, viewer_role.id, scope="SCHOOL", school_id=school_a.id)
        assign(t1.id, m_s2.id, viewer_role.id, scope="SCHOOL", school_id=school_a.id)
        # Keep trust_custom referenced cleanly
        _ = (helper_role, trust_custom)

        # Active SCHOOL-scoped STUDENT_MANAGEMENT entitlement on School Alpha ONLY.
        sm_mod = db.scalar(select(ModuleCatalogue).where(ModuleCatalogue.module_code == "STUDENT_MANAGEMENT"))
        if sm_mod is not None:
            db.add(
                OrganizationModuleEntitlement(
                    organization_id=t1.id,
                    module_id=sm_mod.id,
                    scope_type="SCHOOL",
                    school_id=school_a.id,
                    status="ACTIVE",
                    starts_at=now,
                    ends_at=None,
                    reason="Disposable RBAC-FE-001-R1 QA entitlement",
                    granted_by_operator_id=owner.id,
                )
            )
        db.commit()
        print(f"SEEDED RBAC-FE-001-R1: T1={t1.id} T2={t2.id} SCHOOL_A={school_a.id} SCHOOL_B={school_b.id} STAFF1_M={m_s1.id}")


if __name__ == "__main__":
    main()
