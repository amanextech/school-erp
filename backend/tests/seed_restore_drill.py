"""Puts a little synthetic data into a *disposable* database for the restore drill.

Run only by ``infrastructure/verify-environment.ps1``. Not a test module.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.authn import service as authn_service
from app.authz import service as authz
from app.authz.context import AuthContext, PlatformContext, ScopeType
from app.db.config import app_settings, authority_settings, migrator_settings
from app.db.engine import create_database_engine
from app.db.safety import UnsafeTargetError, validate_disposable_target, validate_settings_consistency
from app.organizations import service
from app.platform import admin, emergency, support
from app.platform import service as platform_service
from app.platform.models import SECURITY, SUPPORT
from tests.org_support import verified_user


def main() -> int:
    try:
        app_cfg = app_settings()
        authority_cfg = authority_settings()
        migrator_cfg = migrator_settings()
        validate_settings_consistency(app_cfg, authority_cfg, migrator_cfg)
        validate_disposable_target(app_cfg, expected_role="seed")
    except UnsafeTargetError as error:
        print(f"Refusing: {error}", file=sys.stderr)
        return 2

    privileged = sessionmaker(create_database_engine(migrator_cfg), expire_on_commit=False)
    # ``info["migrator"]`` lets the shared ``verified_user`` helper create the account.
    application = sessionmaker(
        create_database_engine(app_cfg),
        expire_on_commit=False,
        info={"migrator": privileged},
    )

    authority = sessionmaker(
        create_database_engine(authority_cfg), expire_on_commit=False
    )

    def run(sessions, function, *args, **kwargs):
        if getattr(function, "requires_authority", False) and sessions is application:
            sessions = authority
        with sessions() as session:
            return function(session, *args, **kwargs)

    def verified(operator):
        """Platform authority needs a verified login email (``operator_identity_pending``);
        the drill records that state directly, as the test fixtures do."""
        with privileged() as session, session.begin():
            session.execute(
                text("UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :i"),
                {"i": operator.user_id},
            )
        return operator

    owner = verified(run(privileged, admin.bootstrap, login_email="owner@drill.test"))
    operator = verified(
        run(privileged, admin.add_operator, login_email="s@drill.test", role_code=SUPPORT)
    )
    platform = PlatformContext(actor_user_id=owner.user_id)
    organization = run(
        application,
        service.create_organization,
        platform,
        legal_name="Synthetic Drill Trust",
        display_name="Drill",
        timezone="Asia/Kolkata",
    )
    # FOUNDATION-FIX-002: an appointment is an invitation only. It creates no account and
    # no membership; a verified account for the invited email must accept it.
    invitation = run(
        application,
        platform_service.appoint_first_administrator,
        platform,
        organization_id=organization.id,
        login_email="admin@drill.test",
    )
    admin_user_id = verified_user(application, "admin@drill.test")
    _accepted, member, _assignment = run(
        application,
        authn_service.accept_invitation_by_id,
        invitation_id=invitation.id,
        accepting_user_id=admin_user_id,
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
    guard = verified(
        run(privileged, admin.add_operator, login_email="g@drill.test", role_code=SECURITY)
    )
    suspension = run(
        application,
        emergency.suspend,
        PlatformContext(actor_user_id=guard.user_id),
        organization_id=organization.id,
        user_id=principal.user_id,
        incident_reference="DRILL-0001",
        reason="Synthetic drill",
    )
    second = verified(
        run(privileged, admin.add_operator, login_email="r@drill.test", role_code=SECURITY)
    )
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
