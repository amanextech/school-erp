"""Puts a little synthetic data into a *disposable* database for the restore drill.

Run only by ``infrastructure/verify-environment.ps1``. Not a test module.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.orm import sessionmaker

from app.authz import service as authz
from app.authz.context import AuthContext, PlatformContext, ScopeType
from app.db.config import app_settings, authority_settings, migrator_settings
from app.db.engine import create_database_engine
from app.organizations import service
from app.platform import admin, emergency, support
from app.platform import service as platform_service
from app.platform.models import SECURITY, SUPPORT


def main() -> int:
    if os.environ.get("SCHOOL_ERP_DISPOSABLE") != "1" or app_settings().port == 3306:
        print("Refusing: this is only for a disposable database.", file=sys.stderr)
        return 2

    privileged = sessionmaker(create_database_engine(migrator_settings()), expire_on_commit=False)
    application = sessionmaker(create_database_engine(app_settings()), expire_on_commit=False)

    authority = sessionmaker(
        create_database_engine(authority_settings()), expire_on_commit=False
    )

    def run(sessions, function, *args, **kwargs):
        if getattr(function, "requires_authority", False) and sessions is application:
            sessions = authority
        with sessions() as session:
            return function(session, *args, **kwargs)

    owner = run(privileged, admin.bootstrap, login_email="owner@drill.test")
    operator = run(privileged, admin.add_operator, login_email="s@drill.test", role_code=SUPPORT)
    platform = PlatformContext(actor_user_id=owner.user_id)
    organization = run(
        application,
        service.create_organization,
        platform,
        legal_name="Synthetic Drill Trust",
        display_name="Drill",
        timezone="Asia/Kolkata",
    )
    member = run(
        application,
        platform_service.appoint_first_administrator,
        platform,
        organization_id=organization.id,
        login_email="admin@drill.test",
    )
    context = AuthContext(
        actor_user_id=member.user_id, organization_id=organization.id, scope=ScopeType.TENANT
    )
    school = run(
        application,
        service.create_school,
        context,
        school_code="D1",
        legal_name="Synthetic School શાળા",
        display_name="Drill School",
    )
    campus = run(application, service.create_campus, context, name="Drill Site")
    run(
        application,
        service.assign_campus,
        context,
        school_id=school.id,
        campus_id=campus.id,
        starts_on=date(2026, 4, 1),
    )
    principal = run(application, authz.add_member, context, login_email="p@drill.test")
    role = run(
        application,
        authz.create_role,
        context,
        role_code="PRINCIPAL",
        display_name="Principal",
        permissions=["school.view", "school.manage"],
    )
    run(
        application,
        authz.assign_role,
        context,
        membership_id=principal.id,
        role_id=role.id,
        scope=ScopeType.SCHOOL,
        school_id=school.id,
    )
    run(
        application,
        support.authorize_support,
        context,
        operator_user_id=operator.user_id,
        reason="Synthetic drill",
        actions=["school.view"],
        scope=ScopeType.TENANT,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        correlation_id=str(uuid.uuid4()),
    )
    guard = run(privileged, admin.add_operator, login_email="g@drill.test", role_code=SECURITY)
    suspension = run(
        application,
        emergency.suspend,
        PlatformContext(actor_user_id=guard.user_id),
        organization_id=organization.id,
        user_id=principal.user_id,
        incident_reference="DRILL-0001",
        reason="Synthetic drill",
    )
    second = run(privileged, admin.add_operator, login_email="r@drill.test", role_code=SECURITY)
    run(
        application,
        emergency.review,
        PlatformContext(actor_user_id=second.user_id),
        suspension_id=suspension.id,
        outcome="CONTINUE",
        reason="Synthetic drill",
    )
    print("Synthetic drill data written.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
