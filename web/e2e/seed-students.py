"""Disposable seed for STU-FE-001 (Student Management frontend).

Creates two synthetic Trusts. The first has two Schools (Alpha and Beta). School Alpha holds two students, School
Beta one. Users (all School-scoped except the other Trust's administrator):
  stu.admin   - every Student permission at Alpha
  stu.viewer  - student.view only at Alpha
  stu.partial - view, relationship view/manage and document view (no download, no verify, no contact view) at Alpha
  stu.beta    - every Student permission at Beta
  stu.choice  - every Student permission at Alpha and student.view only at Beta (workspace switching)
  stu.other   - Super Administrator of the second Trust
Passwords come from E2E_WS_PASSWORD (never printed). Refuses to run unless SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-students.py outside disposable environment.")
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
from app.organizations.models import School
from app.organizations.service import create_organization
from app.platform.models import PlatformOperator
from app.students.models import Student, StudentIdentityVersion, StudentSchoolRecord

NAV = ["organization.view", "school.view", "academic.view", "campus.view"]
ALL_STUDENT = [
    "student.view", "student.manage", "student_sensitive.view", "student_sensitive.manage",
    "student_identity.correct", "student_duplicate.review", "student_relationship.view",
    "student_relationship.manage", "student_relationship.verify", "student_relationship.contact_view",
    "student_document.view", "student_document.manage", "student_document.download", "student_document.verify",
    "student_academic.search", "student_identifier.view",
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
        db.commit()

        orgs = {}
        for key, name in (("T1", "Student Trust One"), ("T2", "Student Trust Two")):
            orgs[key] = create_organization(db, ctx, legal_name=name, display_name=name, timezone="Asia/Kolkata")
        schools = {}
        for key, code, name in (("A", "ST-A", "Student School Alpha"), ("B", "ST-B", "Student School Beta")):
            row = School(
                organization_id=orgs["T1"].id, organization_type="TRUST", school_code=code,
                legal_name=f"{name} (Legal Name)", display_name=name, status="ACTIVE",
                contact_email=f"{code.lower()}@school.example", contact_phone="+91 20 5550 0100",
                contact_address=f"{name} Road, Synthetic City",
            )
            db.add(row)
            db.flush()
            schools[key] = row

        def make_role(code, name, perms, school_row) -> Role:
            role = Role(
                organization_id=orgs["T1"].id, role_code=code, display_name=name,
                scope_type="SCHOOL", school_id=school_row.id,
            )
            db.add(role)
            db.flush()
            missing = [c for c in perms if c not in perm_ids]
            if missing:
                sys.exit(f"Unknown permission codes: {missing}")
            db.add_all(RolePermission(organization_id=orgs["T1"].id, role_id=role.id, permission_id=perm_ids[c]) for c in perms)
            db.flush()
            return role

        admin_a = make_role("STU_ADMIN_A", "Student administrator A", NAV + ALL_STUDENT, schools["A"])
        viewer_a = make_role("STU_VIEW_A", "Student viewer A", ["organization.view", "school.view", "student.view"], schools["A"])
        partial_a = make_role(
            "STU_PARTIAL_A", "Student clerk A",
            ["organization.view", "school.view", "student.view", "student.manage", "student_relationship.view",
             "student_relationship.manage", "student_document.view"],
            schools["A"],
        )
        admin_b = make_role("STU_ADMIN_B", "Student administrator B", NAV + ALL_STUDENT, schools["B"])
        viewer_b = make_role("STU_VIEW_B", "Student viewer B", ["organization.view", "school.view", "student.view"], schools["B"])

        def user(username: str, first: str) -> UserAccount:
            account = UserAccount(username=username, login_email=None, first_name=first, last_name="Student", account_status="ACTIVE")
            db.add(account)
            db.flush()
            db.add(PasswordCredential(user_id=account.id, password_hash=hash_password(PASSWORD), algorithm="argon2id", password_updated_at=now))
            db.flush()
            return account

        def member(account: UserAccount, org) -> OrganizationMembership:
            row = OrganizationMembership(organization_id=org.id, user_id=account.id, membership_status="ACTIVE", joined_at=now)
            db.add(row)
            db.flush()
            return row

        def assign(m: OrganizationMembership, role: Role, school_row: School | None = None) -> None:
            db.add(
                RoleAssignment(
                    organization_id=m.organization_id, membership_id=m.id, role_id=role.id,
                    scope_type="SCHOOL" if school_row else "TENANT", school_id=school_row.id if school_row else None,
                    starts_at=now - timedelta(minutes=5), status="ACTIVE",
                )
            )
            db.flush()

        super_t2 = db.scalar(select(Role).where(Role.organization_id == orgs["T2"].id, Role.role_code == SUPER_ADMIN_ROLE_CODE))
        admin_user = user("stu.admin", "Admin")
        assign(member(admin_user, orgs["T1"]), admin_a, schools["A"])
        assign(member(user("stu.viewer", "Viewer"), orgs["T1"]), viewer_a, schools["A"])
        assign(member(user("stu.partial", "Clerk"), orgs["T1"]), partial_a, schools["A"])
        assign(member(user("stu.beta", "Beta"), orgs["T1"]), admin_b, schools["B"])
        choice = member(user("stu.choice", "Choice"), orgs["T1"])
        assign(choice, admin_a, schools["A"])
        assign(choice, viewer_b, schools["B"])
        assign(member(user("stu.other", "Other"), orgs["T2"]), super_t2)

        def student(school_row, name, dob) -> Student:
            row = Student(organization_id=orgs["T1"].id, origin_school_id=school_row.id, status="ACTIVE", created_by_user_id=admin_user.id)
            db.add(row)
            db.flush()
            db.add_all([
                StudentIdentityVersion(
                    organization_id=orgs["T1"].id, student_id=row.id, version_number=1, full_name=name,
                    given_name=name.split()[0], family_name=name.split()[-1], preferred_name=None, date_of_birth=dob,
                    change_kind="INITIAL", changed_by_user_id=admin_user.id,
                ),
                StudentSchoolRecord(
                    organization_id=orgs["T1"].id, student_id=row.id, school_id=school_row.id, status="ACTIVE",
                    origin="CREATED", started_on=date(2026, 4, 1), created_by_user_id=admin_user.id,
                ),
            ])
            db.flush()
            return row

        alpha_1 = student(schools["A"], "Asha Rao", date(2015, 6, 1))
        alpha_2 = student(schools["A"], "Ravi Kumar", date(2014, 2, 3))
        beta_1 = student(schools["B"], "Beta Pupil", date(2013, 9, 9))
        # Two look-alikes (similar names, same birth date) so that a duplicate scan opens a case.
        student(schools["A"], "Kiran Shah", date(2011, 5, 5))
        student(schools["A"], "Kiran Shaw", date(2011, 5, 5))
        db.commit()
        print(
            f"STU_SEEDED T1={orgs['T1'].id} T2={orgs['T2'].id} A={schools['A'].id} B={schools['B'].id} "
            f"S1={alpha_1.id} S2={alpha_2.id} SB={beta_1.id}"
        )


if __name__ == "__main__":
    main()
