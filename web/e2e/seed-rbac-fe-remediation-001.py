"""Disposable seed for RBAC-FE-REMEDIATION-001 browser verification.

Runs the Batch 3 seed (which already holds one expired delegation), then adds what a browser cannot
create or wait for: a second subject, one delegation already in force and one not yet started, an
advisory rule a School administrator can meet, and a Trust-wide role with a student permission.
Refuses to run outside a disposable environment.
"""

from __future__ import annotations

import importlib
import os
import pkgutil
import runpy
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1":
    sys.exit("Refusing to run seed-rbac-fe-remediation-001.py outside disposable environment.")

runpy.run_path(str(Path(__file__).with_name("seed-rbac-fe-batch-003.py")), run_name="__main__")

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app  # noqa: E402

for module in pkgutil.walk_packages(app.__path__, "app."):
    if module.name.rsplit(".", 1)[-1].endswith("models"):
        importlib.import_module(module.name)

from app.academics.extended_models import AcademicSubject, CurriculumOffering  # noqa: E402
from app.academics.models import AcademicClass  # noqa: E402
from app.authz.models import (  # noqa: E402
    OrganizationMembership,
    Permission,
    PermissionDelegation,
    RbacSodRule,
    Role,
    RoleAssignment,
    RolePermission,
    UserAccount,
)
from app.db.config import migrator_settings  # noqa: E402
from app.db.engine import create_database_engine  # noqa: E402
from app.organizations.models import School  # noqa: E402


def main() -> None:
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    engine = create_database_engine(migrator_settings())
    with Session(engine) as db:
        school = db.scalar(select(School).where(School.school_code == "RBAC-A"))
        org = school.organization_id
        permission_ids = dict(db.execute(select(Permission.code, Permission.id)).all())

        def membership(username: str) -> OrganizationMembership:
            return db.scalar(
                select(OrganizationMembership)
                .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
                .where(OrganizationMembership.organization_id == org, UserAccount.username == username)
            )

        klass = db.scalar(select(AcademicClass).where(AcademicClass.school_id == school.id))
        science = AcademicSubject(organization_id=org, school_id=school.id, subject_code="SCI", name="Science")
        db.add(science)
        db.flush()
        db.add(CurriculumOffering(organization_id=org, school_id=school.id, config_id=klass.config_id,
                                  subject_id=science.id, class_id=klass.id, subject_code_snapshot="SCI",
                                  subject_name_snapshot="Science"))

        grantor = membership("rbac.trust1")
        source = db.scalar(select(RoleAssignment.id).where(RoleAssignment.membership_id == grantor.id).limit(1))
        for code, starts, ends, reason in (
            ("campus.view", now - timedelta(hours=1), now + timedelta(days=5), "Synthetic cover in force"),
            ("academic.view", now + timedelta(days=2), now + timedelta(days=5), "Synthetic cover not yet started"),
        ):
            db.add(PermissionDelegation(
                organization_id=org, delegation_kind="GENERAL_PERMISSION", grantor_membership_id=grantor.id,
                recipient_membership_id=membership("rbac.staff1").id, permission_id=permission_ids[code],
                scope_type="SCHOOL", school_id=school.id, is_continuing=False, source_assignment_id=source,
                starts_at=starts, ends_at=ends, reason=reason, status="ACTIVE", granted_by_user_id=grantor.user_id,
            ))

        db.add(RbacSodRule(
            organization_id=org, rule_code="STAFF_STUDENTS", display_name="Staff list and student records",
            description="Synthetic advisory rule", permission_a_code="membership.view",
            permission_b_code="student.view", severity="ADVISORY", status="ACTIVE",
        ))
        viewer = Role(organization_id=org, role_code="STUDENT_VIEWER", display_name="Student Viewer",
                      description="Synthetic", is_system_role=False, status="ACTIVE", scope_type="TENANT")
        db.add(viewer)
        db.flush()
        db.add(RolePermission(organization_id=org, role_id=viewer.id, permission_id=permission_ids["student.view"],
                              grant_status="ACTIVE"))
        db.commit()
        print("SEEDED RBAC-FE-REMEDIATION-001")


main()
