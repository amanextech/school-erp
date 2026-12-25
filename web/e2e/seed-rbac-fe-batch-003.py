"""Disposable seed for RBAC-FE-BATCH-003 browser verification.

Runs the Batch 2 seed, then adds one already-expired delegation (the interface cannot create one
in the past). Everything else is created in the browser. Refuses to run outside a disposable
environment.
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
    sys.exit("Refusing to run seed-rbac-fe-batch-003.py outside disposable environment.")

runpy.run_path(str(Path(__file__).with_name("seed-rbac-fe-batch-002.py")), run_name="__main__")

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import app  # noqa: E402
from app.authz.models import (  # noqa: E402
    OrganizationMembership,
    Permission,
    PermissionDelegation,
    RoleAssignment,
    UserAccount,
)
from app.db.config import migrator_settings  # noqa: E402
from app.db.engine import create_database_engine  # noqa: E402
from app.organizations.models import School  # noqa: E402


def main() -> None:
    # The delegation row references tables across the application: register every model module.
    for module in pkgutil.walk_packages(app.__path__, "app."):
        if module.name.rsplit(".", 1)[-1].endswith("models"):
            importlib.import_module(module.name)
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    engine = create_database_engine(migrator_settings())
    with Session(engine) as db:
        school = db.scalar(select(School).where(School.school_code == "RBAC-A"))
        org = school.organization_id

        def membership(username: str) -> OrganizationMembership:
            return db.scalar(
                select(OrganizationMembership)
                .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
                .where(OrganizationMembership.organization_id == org, UserAccount.username == username)
            )

        grantor = membership("rbac.trust1")
        db.add(PermissionDelegation(
            organization_id=org,
            delegation_kind="GENERAL_PERMISSION",
            grantor_membership_id=grantor.id,
            recipient_membership_id=membership("rbac.classteacher").id,
            permission_id=db.scalar(select(Permission.id).where(Permission.code == "campus.view")),
            scope_type="SCHOOL",
            school_id=school.id,
            is_continuing=False,
            source_assignment_id=db.scalar(
                select(RoleAssignment.id).where(RoleAssignment.membership_id == grantor.id).limit(1)
            ),
            starts_at=now - timedelta(days=10),
            ends_at=now - timedelta(days=5),
            reason="Synthetic cover that has ended",
            status="ACTIVE",
            granted_by_user_id=grantor.user_id,
        ))
        db.commit()
        print("SEEDED RBAC-FE-BATCH-003")


main()
