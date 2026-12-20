"""Disposable seed for STU-FE-002 (registration, numbering and imports).

Two synthetic Trusts. Trust One has Schools Alpha and Beta. Alpha holds Asha Rao, Ravi Kumar and Priya Menon (no numbers
yet), plus two returning students (Meera Joshi, Kavya Pillai) who each have an earlier, ended school record with a
General Register entry and a GR number, and a new live record, so the readmission decision gate applies (the school has
no GR rule). Alpha has no numbering scheme: the browser journey creates them. Beta holds one student.
Users:
  reg.admin   - every numbering, register, import and student permission at Alpha
  reg.clerk   - view/manage, number allocation, register entries, imports (upload + execute) but NOT number correction,
                register decisions, numbering configuration or duplicate review
  reg.viewer  - view, identifier view, report view, import view, numbering view (read only)
  reg.beta    - every permission at Beta
  reg.other   - Super Administrator of the second Trust
Also writes the synthetic import files to <temp>/stu-fe-002-fixtures. Passwords come from E2E_WS_PASSWORD (never printed).
Refuses to run unless SCHOOL_ERP_DISPOSABLE == "1".
"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import uuid
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-student-registers.py outside disposable environment.")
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
import app.numbering.models  # noqa: F401  (resolves the allocation foreign key)
from app.students.register_models import GeneralRegisterEntry, StudentIdentifier

NAV = ["organization.view", "school.view", "academic.view", "campus.view"]
ALL_STUDENT = [
    "student.view", "student.manage", "student_duplicate.review", "student_identifier.view", "student_identifier.allocate",
    "student_identifier.correct", "student_register.manage", "student_register.decide", "student_report.view",
    "student_report.export", "student_import.view", "student_import.upload", "student_import.execute",
    "numbering.view", "numbering.manage",
]
CLERK = [
    "organization.view", "school.view", "student.view", "student.manage", "student_identifier.view",
    "student_identifier.allocate", "student_register.manage", "student_report.view", "student_import.view",
    "student_import.upload", "student_import.execute", "numbering.view",
]
VIEWER = [
    "organization.view", "school.view", "student.view", "student_identifier.view", "student_report.view",
    "student_import.view", "numbering.view",
]


def _col(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _xlsx(rows: list[list[str]]) -> bytes:
    def cell(col: int, row: int, value: str) -> str:
        return f'<c r="{_col(col)}{row}" t="inlineStr"><is><t>{value}</t></is></c>'

    sheet = "".join(f'<row r="{r}">' + "".join(cell(c, r, v) for c, v in enumerate(vals)) + "</row>" for r, vals in enumerate(rows, start=1))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'/>")
        z.writestr("xl/workbook.xml", "<workbook xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'/>")
        z.writestr("xl/styles.xml", "<styleSheet xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'><cellXfs count='1'><xf numFmtId='0'/></cellXfs></styleSheet>")
        z.writestr("xl/worksheets/sheet1.xml", "<worksheet xmlns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'><sheetData>" + sheet + "</sheetData></worksheet>")
    return buffer.getvalue()


def write_fixtures() -> None:
    """Synthetic import files, read by the browser journey from the same temporary folder."""
    folder = Path(tempfile.gettempdir()) / "stu-fe-002-fixtures"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "students.csv").write_text(
        "full_name,date_of_birth\nNikhil Rane,2013-03-03\nRahul Mehta,2012-07-07\n,2011-01-01\nAsha Rao,2015-06-01\n", encoding="utf-8"
    )
    (folder / "legacy.csv").write_text(
        "full_name,date_of_birth,admission_number\nVikram Desai,2013-08-08,OLD-100\n", encoding="utf-8"
    )
    (folder / "dups.csv").write_text("full_name,date_of_birth\nRavi Kumar,2014-02-03\nAnita Roy,2010-05-05\n", encoding="utf-8")
    (folder / "students.xlsx").write_bytes(_xlsx([["full_name", "date_of_birth"], ["Sanjay Kulkarni", "2012-12-12"]]))
    (folder / "notes.pdf").write_bytes(b"%PDF-1.4 not a student file")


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

        admin_a = make_role("REG_ADMIN_A", "Registration administrator A", NAV + ALL_STUDENT, schools["A"])
        clerk_a = make_role("REG_CLERK_A", "Registration clerk A", CLERK, schools["A"])
        viewer_a = make_role("REG_VIEW_A", "Registration viewer A", VIEWER, schools["A"])
        admin_b = make_role("REG_ADMIN_B", "Registration administrator B", NAV + ALL_STUDENT, schools["B"])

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
        admin_user = user("reg.admin", "Admin")
        assign(member(admin_user, orgs["T1"]), admin_a, schools["A"])
        assign(member(user("reg.clerk", "Clerk"), orgs["T1"]), clerk_a, schools["A"])
        assign(member(user("reg.viewer", "Viewer"), orgs["T1"]), viewer_a, schools["A"])
        assign(member(user("reg.beta", "Beta"), orgs["T1"]), admin_b, schools["B"])
        assign(member(user("reg.other", "Other"), orgs["T2"]), super_t2)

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
        alpha_3 = student(schools["A"], "Priya Menon", date(2013, 1, 15))
        beta_1 = student(schools["B"], "Beta Pupil", date(2013, 9, 9))

        def returning(name, dob, gr_value):
            """An earlier, ended record with a register entry and a GR number, then a new live record."""
            row = Student(organization_id=orgs["T1"].id, origin_school_id=schools["A"].id, status="ACTIVE", created_by_user_id=admin_user.id)
            db.add(row)
            db.flush()
            db.add(StudentIdentityVersion(
                organization_id=orgs["T1"].id, student_id=row.id, version_number=1, full_name=name,
                given_name=name.split()[0], family_name=name.split()[-1], preferred_name=None, date_of_birth=dob,
                change_kind="INITIAL", changed_by_user_id=admin_user.id,
            ))
            earlier = StudentSchoolRecord(
                organization_id=orgs["T1"].id, student_id=row.id, school_id=schools["A"].id, status="ENDED",
                origin="CREATED", started_on=date(2024, 4, 1), ended_on=date(2025, 3, 31), created_by_user_id=admin_user.id,
            )
            db.add(earlier)
            db.flush()
            gr = StudentIdentifier(
                organization_id=orgs["T1"].id, school_id=schools["A"].id, student_id=row.id,
                student_school_record_id=earlier.id, registry_type="GR_NO", identifier_value=gr_value, status="CURRENT",
                source="MANUAL", effective_on=date(2024, 4, 1), reason="Synthetic earlier register", issued_by_user_id=admin_user.id,
            )
            db.add(gr)
            db.flush()
            db.add(GeneralRegisterEntry(
                organization_id=orgs["T1"].id, school_id=schools["A"].id, student_id=row.id,
                student_school_record_id=earlier.id, registered_on=date(2024, 4, 1), status="WITHDRAWN",
                exit_on=date(2025, 3, 31), gr_identifier_id=gr.id, created_by_user_id=admin_user.id,
            ))
            db.add(StudentSchoolRecord(
                organization_id=orgs["T1"].id, student_id=row.id, school_id=schools["A"].id, status="ACTIVE",
                origin="READMISSION", started_on=date(2026, 4, 1), created_by_user_id=admin_user.id,
            ))
            db.flush()
            return row

        returning("Meera Joshi", date(2012, 8, 2), "GR-0042")
        returning("Kavya Pillai", date(2011, 11, 11), "GR-0043")
        db.commit()
        print(
            f"STU_SEEDED T1={orgs['T1'].id} T2={orgs['T2'].id} A={schools['A'].id} B={schools['B'].id} "
            f"S1={alpha_1.id} S2={alpha_2.id} S3={alpha_3.id} SB={beta_1.id}"
        )
    write_fixtures()


if __name__ == "__main__":
    main()
