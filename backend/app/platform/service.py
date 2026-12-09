"""Platform actions available to the application, each checked against the database.

None of them reads tenant records. Creating and suspending organizations is in
``app.organizations.service``; managing operators is administrative tooling only
(``app.platform.admin``), because no application identity can write those tables.

The platform has no ordinary way to deactivate a customer's account. The only one is
the emergency suspension in ``app.platform.emergency``.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import platform_event, tenant_event
from app.authz.access import lock_organization
from app.authz.context import PlatformContext, ScopeType
from app.authz.models import OrganizationMembership, Role, RoleAssignment, UserAccount
from app.authz.service import new_member
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, NotFound
from app.organizations.models import ACTIVE
from app.platform.models import OWNER, PlatformOperator, PlatformRoleAssignment
from app.validation import email_value


def _platform_only(context: object) -> None:
    if type(context) is not PlatformContext:
        raise AccessDenied("A platform context is required.")


def require_platform_role(session: Session, context: object, *roles: str) -> int:
    """The operator's id, if they currently hold one of ``roles``."""
    _platform_only(context)
    held = session.scalar(
        select(PlatformOperator.id)
        .join(PlatformRoleAssignment, PlatformRoleAssignment.operator_id == PlatformOperator.id)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
        .where(
            PlatformOperator.user_id == context.actor_user_id,
            PlatformOperator.status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            PlatformRoleAssignment.role_code.in_(roles),
            PlatformRoleAssignment.status == ACTIVE,
        )
        .limit(1)
    )
    if held is None:
        raise AccessDenied(f"Platform authority is required: {sorted(roles)}.")
    return held


def require_platform_owner(session: Session, context: object) -> None:
    require_platform_role(session, context, OWNER)


@authority_operation
@guarded("platform.organization.appoint_administrator")
def appoint_first_administrator(
    session: Session, context: PlatformContext, *, organization_id: int, login_email: str
) -> OrganizationMembership:
    """Create a new organization's first administrator, once.

    Refused if the organization has ever had one, so this is not a way back into a
    running tenant. The account is new and unverified: it can do nothing until
    Milestone 1B authenticates its owner.
    """
    _platform_only(context)
    login_email = email_value(login_email)
    with service_transaction(session):
        organization = lock_organization(session, organization_id, exclusive=True)
        require_platform_owner(session, context)
        if organization is None:
            raise NotFound("Organization not found.")
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        role = session.scalar(
            select(Role).where(Role.organization_id == organization_id, Role.is_system_role)
        )
        if role is None:
            raise Conflict("The organization has no administrator role.")
        if session.scalar(
            select(RoleAssignment.id)
            .where(
                RoleAssignment.organization_id == organization_id,
                RoleAssignment.role_id == role.id,
            )
            .limit(1)
        ):
            raise Conflict("The organization has already had an administrator.")
        membership = new_member(session, organization_id, login_email, context.actor_user_id)
        session.flush()
        assignment = RoleAssignment(
            organization_id=organization_id,
            membership_id=membership.id,
            role_id=role.id,
            scope_type=ScopeType.TENANT.value,
            starts_at=session.scalar(select(UTC_NOW)),
            created_by_user_id=context.actor_user_id,
        )
        session.add(assignment)
        action = "organization.first_administrator_appointed"
        tenant_event(
            session,
            context,
            action,
            assignment,
            organization_id=organization_id,
            changes={"membership_id": membership.id, "role_id": role.id},
        )
        platform_event(
            session, context, action, membership, organization_id=organization_id
        )
    return membership
