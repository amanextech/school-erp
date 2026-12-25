"""Disposable seed for RBAC-FE-BATCH-002 browser verification.

Runs the Batch 1 seed (two synthetic Trusts, School admin and Principal), then adds, for School
Alpha only: an academic structure with a current and a past year, a teaching office role held by
rbac.school_a, two teachers without any teaching assignment yet, and synthetic students and guardians.
Teaching assignments, exceptions and individual permissions are created in the browser.

Refuses to run outside a disposable environment.
"""

from __future__ import annotations

import os
import runpy
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-rbac-fe-batch-002.py outside disposable environment.")

runpy.run_path(str(Path(__file__).with_name("seed-rbac-fe-batch-001.py")), run_name="__main__")

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.academics.extended_models import AcademicSubject, CurriculumOffering  # noqa: E402
from app.academics.models import AcademicClass, AcademicSection, AcademicYear, SchoolAcademicConfig  # noqa: E402
from app.authn.models import PasswordCredential  # noqa: E402
from app.authn.passwords import hash_password  # noqa: E402
from app.authz.models import (  # noqa: E402
    OrganizationMembership,
    Permission,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
)
from app.db.config import migrator_settings  # noqa: E402
from app.db.engine import create_database_engine  # noqa: E402
from app.organizations.models import School  # noqa: E402
from app.students.academic_ops_models import StudentSubjectEnrollment  # noqa: E402
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement  # noqa: E402
from app.students.models import (  # noqa: E402
    Student,
    StudentIdentityVersion,
    StudentPersonalDetail,
    StudentSchoolRecord,
)
from app.students.relationship_models import RelatedPerson, StudentGuardianRelationship  # noqa: E402


def main() -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    today = (datetime.now(UTC) + timedelta(hours=5, minutes=30)).date()
    engine = create_database_engine(migrator_settings())
    with Session(engine) as db:
        school = db.scalar(select(School).where(School.school_code == "RBAC-A"))
        org = school.organization_id
        ids = {"organization_id": org, "school_id": school.id}
        permission_ids = dict(db.execute(select(Permission.code, Permission.id)).all())

        def role(code: str, name: str, permissions) -> Role:
            item = Role(
                organization_id=org, role_code=code, display_name=name, description=f"Synthetic {name}",
                is_system_role=False, status="ACTIVE", scope_type="SCHOOL", school_id=school.id,
            )
            db.add(item)
            db.flush()
            db.add_all(
                RolePermission(organization_id=org, role_id=item.id, permission_id=permission_ids[c], grant_status="ACTIVE")
                for c in permissions
            )
            return item

        def assign(membership_id: int, role_id: int) -> None:
            db.add(RoleAssignment(
                organization_id=org, membership_id=membership_id, role_id=role_id, status="ACTIVE",
                starts_at=now, scope_type="SCHOOL", school_id=school.id,
            ))

        def person(username: str, first: str, last: str) -> int:
            user = UserAccount(
                username=username, login_email=f"{username}@synthetic.example", email_verified_at=now,
                first_name=first, last_name=last, account_status="ACTIVE",
            )
            db.add(user)
            db.flush()
            db.add(PasswordCredential(
                user_id=user.id, password_hash=hash_password(os.environ["E2E_RBAC_PASSWORD"]),
                algorithm="argon2id", password_updated_at=now,
            ))
            member = OrganizationMembership(organization_id=org, user_id=user.id, membership_status="ACTIVE", joined_at=now)
            db.add(member)
            db.flush()
            return member.id

        office = role("TEACHING_OFFICE", "Teaching Office", [
            "organization.view", "school.view", "membership.view", "role.view", "role.manage", "role.assign",
            "teaching_assignment.view", "teaching_assignment.manage", "academic.view", "student.view",
            "student_enrollment.view", "student_roster.view", "student_subject.view",
            "student_relationship.view", "student_relationship.manage", "student_relationship.contact_view",
        ])
        admin = db.scalar(
            select(OrganizationMembership.id)
            .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
            .where(OrganizationMembership.organization_id == org, UserAccount.username == "rbac.school_a")
        )
        assign(admin, office.id)

        # School staff with a role that grants neither school.view nor anything about students.
        class_teacher = person("rbac.classteacher", "Kavya", "Classteacher")
        assign(class_teacher, role("SUPPORT_STAFF", "Support Staff", ["campus.view"]).id)
        subject_teacher = person("rbac.subjectteacher", "Sanjay", "Subjectteacher")
        assign(subject_teacher, role("TEACHING_STAFF", "Teaching Staff", ["school.view"]).id)

        config = SchoolAcademicConfig(**ids, config_code="CFG1", name="Config", status="ACTIVE",
                                      effective_from=today - timedelta(days=900))
        db.add(config)
        db.flush()
        klass = AcademicClass(**ids, config_id=config.id, class_code="C7", name="Class Seven")
        maths = AcademicSubject(**ids, subject_code="MATH", name="Mathematics")
        db.add_all([klass, maths])
        db.flush()
        a = AcademicSection(**ids, config_id=config.id, class_id=klass.id, section_code="A", name="A")
        b = AcademicSection(**ids, config_id=config.id, class_id=klass.id, section_code="B", name="B")
        offering = CurriculumOffering(**ids, config_id=config.id, subject_id=maths.id, class_id=klass.id,
                                      subject_code_snapshot="MATH", subject_name_snapshot="Mathematics")
        current = AcademicYear(**ids, academic_config_id=config.id, year_code="NOW", name="Current Year", status="ACTIVE",
                               starts_on=today - timedelta(days=100), ends_on=today + timedelta(days=200))
        past = AcademicYear(**ids, academic_config_id=config.id, year_code="OLD", name="Past Year", status="CLOSED",
                            starts_on=today - timedelta(days=600), ends_on=today - timedelta(days=250))
        db.add_all([a, b, offering, current, past])
        db.flush()

        def student(name: str, section, *, previous: bool = False, guardian: bool = False) -> None:
            year = past if previous else current
            started = year.starts_on if previous else today - timedelta(days=60)
            ended = year.ends_on if previous else None
            record = Student(organization_id=org, origin_school_id=school.id)
            db.add(record)
            db.flush()
            school_record = StudentSchoolRecord(**ids, student_id=record.id, started_on=started)
            db.add_all([
                school_record,
                StudentIdentityVersion(organization_id=org, student_id=record.id, version_number=1, full_name=name,
                                       date_of_birth=date(2014, 5, 2), change_kind="INITIAL"),
                StudentPersonalDetail(organization_id=org, student_id=record.id, gender="FEMALE"),
            ])
            db.flush()
            enrollment = StudentEnrollment(
                **ids, student_id=record.id, student_school_record_id=school_record.id, academic_year_id=year.id,
                config_id=config.id, status="ENDED" if previous else "ACTIVE", started_on=started, ended_on=ended,
                end_reason="Year complete" if previous else None, activated_at=now,
            )
            db.add(enrollment)
            db.flush()
            db.add(StudentEnrollmentPlacement(
                **ids, student_id=record.id, enrollment_id=enrollment.id, config_id=config.id, class_id=klass.id,
                section_id=section.id, effective_from=started, effective_to=ended,
                status="HISTORICAL" if previous else "CURRENT",
            ))
            db.add(StudentSubjectEnrollment(
                **ids, student_id=record.id, enrollment_id=enrollment.id, config_id=config.id,
                offering_id=offering.id, subject_id=maths.id, selection_kind="MANDATORY",
                effective_from=started, effective_to=ended, status="ENDED" if previous else "ACTIVE",
            ))
            if guardian:
                for index, (kind, label) in enumerate((("MOTHER", "Mother"), ("FATHER", "Father"))):
                    related = RelatedPerson(
                        organization_id=org, origin_school_id=school.id, full_name=f"{label} of {name}",
                        mobile_number=f"+91980000000{index + 1}", email=f"{label.lower()}@synthetic.example",
                    )
                    db.add(related)
                    db.flush()
                    db.add(StudentGuardianRelationship(organization_id=org, student_id=record.id, person_id=related.id,
                                                       relationship_type=kind, started_on=started))

        student("Asha Synthetic", a, guardian=True)
        student("Bina Synthetic", b)
        student("Dev Synthetic", a, previous=True)
        db.commit()
        print(f"SEEDED RBAC-FE-BATCH-002: school={school.id}")


main()
