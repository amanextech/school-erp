"""Support-access grants: given, withdrawn and inspected by the customer.

Use of a grant is checked in ``app.authz.access`` on every operation, so expiry and
revocation need no cleanup job. What is done under a grant is audited where it is
done (``app.audit``).

A grant is temporary authority derived from the person who gave it: it records the
assignments it rests on and stops with them. It can never be extended; renewing is a
new decision and a new grant, which may point to the earlier one.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import platform_event, security_change, tenant_event
from app.authz.access import delegation_sources, lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.authz.models import DelegationSource, OrganizationMembership, Permission, UserAccount
from app.authz.permissions import SCHOOL_APPLICABLE, SUPPORT_GRANTABLE
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import ACTIVE, School
from app.platform.models import (
    MAX_SUPPORT_DAYS,
    PlatformOperator,
    SupportAccessGrant,
    SupportAccessGrantAction,
)
from app.validation import instant_value, text_value


def _customer(context: object) -> AuthContext:
    # Support access cannot extend, copy or revoke itself.
    if type(context) is not AuthContext:
        raise AccessDenied("Only a tenant user can manage support access.")
    return context


def _membership_id(session: Session, context: AuthContext) -> int:
    return session.scalar(
        select(OrganizationMembership.id).where(
            OrganizationMembership.organization_id == context.organization_id,
            OrganizationMembership.user_id == context.actor_user_id,
            OrganizationMembership.membership_status == ACTIVE,
        )
    )


@authority_operation
@guarded("support_grant.authorize")
def authorize_support(
    session: Session,
    context: AuthContext,
    *,
    operator_user_id: int,
    reason: str,
    actions: Iterable[str],
    scope: ScopeType,
    expires_at: datetime,
    correlation_id: str,
    school_id: int | None = None,
    starts_at: datetime | None = None,
    renews_grant_id: int | None = None,
) -> SupportAccessGrant:
    """Let one operator do named things, here, until a stated time."""
    context = _customer(context)
    if not isinstance(scope, ScopeType) or (scope is ScopeType.SCHOOL) != (school_id is not None):
        raise InvalidInput("SCHOOL scope needs a school; TENANT scope takes none.")
    reason = text_value(reason, "reason", 500)
    codes = frozenset() if isinstance(actions, str) else frozenset(actions)
    if not codes or codes - SUPPORT_GRANTABLE:
        raise InvalidInput(f"actions must be chosen from {sorted(SUPPORT_GRANTABLE)}.")
    if scope is ScopeType.SCHOOL and codes - SCHOOL_APPLICABLE:
        raise InvalidInput("A school grant cannot include organization-wide actions.")
    try:
        correlation_id = str(uuid.UUID(correlation_id))
    except (TypeError, ValueError, AttributeError) as error:
        raise InvalidInput("correlation_id must be a UUID.") from error
    expires_at = instant_value(expires_at, "expires_at")
    starts_at = None if starts_at is None else instant_value(starts_at, "starts_at")

    with service_transaction(session):
        organization = lock_organization(session, context.organization_id, exclusive=True)
        access = resolve(session, context)
        access.require("support_grant.authorize")
        for code in codes:
            access.require(code, school_id)
        # Platform staff never authorize their own (or any) support access: the customer does.
        if operator_user_id == context.actor_user_id or session.scalar(
            select(PlatformOperator.id).where(PlatformOperator.user_id == context.actor_user_id)
        ):
            raise AccessDenied(
                "Support access is authorized by the customer, never by or for the same person.",
                reason="SELF_GRANT_FORBIDDEN",
            )
        if organization.status != ACTIVE:
            raise Conflict("The organization is not active.")
        # Idempotent on the caller's key: a retry returns the grant it already made.
        repeat = session.scalar(
            select(SupportAccessGrant).where(
                SupportAccessGrant.organization_id == organization.id,
                SupportAccessGrant.correlation_id == correlation_id,
            )
        )
        if repeat is not None:
            if repeat.starts_at_explicit is None:
                raise Conflict(
                    "Idempotency-Key was already used for a historical support grant whose start-time intent cannot be verified."
                )
            held = _actions_of(session, organization.id, repeat.id)
            if (
                repeat.authorized_by_membership_id != _membership_id(session, context)
                or session.scalar(
                    select(PlatformOperator.user_id).where(PlatformOperator.id == repeat.operator_id)
                )
                != operator_user_id
                or repeat.scope_type != scope.value
                or repeat.school_id != school_id
                or held != codes
                or repeat.starts_at_explicit != (starts_at is not None)
                or (starts_at is not None and repeat.starts_at != starts_at)
                or repeat.expires_at != expires_at
                or repeat.reason != reason
                or repeat.renews_grant_id != renews_grant_id
            ):
                raise Conflict("Idempotency-Key was already used for a different support grant.")
            return repeat
        if school_id is not None:
            school = session.scalar(
                select(School).where(
                    School.organization_id == organization.id, School.id == school_id
                )
            )
            if school is None:
                raise NotFound("School not found.")
            if school.status != ACTIVE:
                raise Conflict("The school is not active.")
        operator_id = session.scalar(
            select(PlatformOperator.id)
            .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
            .where(
                PlatformOperator.user_id == operator_user_id,
                PlatformOperator.status == ACTIVE,
                UserAccount.account_status == ACTIVE,
            )
        )
        if operator_id is None:
            raise NotFound("Operator not found.")

        now = session.scalar(select(UTC_NOW))
        start = starts_at or now
        if start < now - timedelta(minutes=5):
            raise InvalidInput("Support access cannot be back-dated.")
        # Also within seven days of this decision, so that grants dated ahead cannot
        # be stacked into a longer period.
        limit = timedelta(days=MAX_SUPPORT_DAYS)
        if expires_at <= max(start, now) or expires_at > min(start, now) + limit:
            raise InvalidInput(
                f"expires_at must be within {MAX_SUPPORT_DAYS} days of now and of the start."
            )
        sources, cap = delegation_sources(
            session, context, codes | {"support_grant.authorize"}, school_id
        )
        if cap is not None and expires_at > cap:
            raise AccessDenied(
                f"Your authority for this ends at {cap:%Y-%m-%d %H:%M:%S} UTC; the grant"
                " must expire no later.",
                reason="TEMPORARY_AUTHORITY",
            )
        if renews_grant_id is not None:
            earlier = _own_grant(session, context, renews_grant_id)
            if earlier.operator_id != operator_id:
                raise InvalidInput("A renewal is for the same operator.")

        grant = SupportAccessGrant(
            organization_id=organization.id,
            scope_type=scope.value,
            school_id=school_id,
            operator_id=operator_id,
            authorized_by_membership_id=_membership_id(session, context),
            reason=reason,
            starts_at=start,
            starts_at_explicit=starts_at is not None,
            expires_at=expires_at,
            correlation_id=correlation_id,
            renews_grant_id=renews_grant_id,
        )
        session.add(grant)
        session.flush()
        session.add_all(
            SupportAccessGrantAction(
                organization_id=organization.id, grant_id=grant.id, permission_id=permission_id
            )
            for permission_id in session.scalars(
                select(Permission.id).where(Permission.code.in_(codes))
            ).all()
        )
        session.add_all(
            DelegationSource(
                organization_id=organization.id,
                source_assignment_id=source,
                dependent_grant_id=grant.id,
            )
            for source in sources
        )
        _record(
            session,
            context,
            grant,
            "support_grant.authorized",
            {
                "operator_user_id": operator_user_id,
                "actions": codes,
                "scope_type": scope.value,
                "starts_at": start,
                "expires_at": expires_at,
                "renews_grant_id": renews_grant_id,
                "request_key": correlation_id,
            },
        )
    return grant


def _actions_of(session: Session, organization_id: int, grant_id: int) -> frozenset[str]:
    return frozenset(
        session.scalars(
            select(Permission.code)
            .join(SupportAccessGrantAction, SupportAccessGrantAction.permission_id == Permission.id)
            .where(
                SupportAccessGrantAction.organization_id == organization_id,
                SupportAccessGrantAction.grant_id == grant_id,
            )
        )
    )


def grant_actions(session: Session, organization_id: int, grant_id: int) -> frozenset[str]:
    """The actions a grant covers (for responses; grants are never edited)."""
    return _actions_of(session, organization_id, grant_id)


def _record(
    session: Session,
    context: AuthContext,
    grant: SupportAccessGrant,
    action: str,
    changes: dict,
) -> None:
    """Both histories: the customer's, and the platform's record of its own access."""
    tenant_event(session, context, action, grant, changes=changes)
    platform_event(
        session,
        context,
        action,
        grant,
        organization_id=grant.organization_id,
        changes=changes,
    )
    security_change(
        session,
        context,
        grant.organization_id,
        "SUPPORT_GRANT",
        action,
        reason="REVOKED" if action.endswith("revoked") else "AUTHORIZED",
        school_id=grant.school_id,
    )


def _own_grant(session: Session, context: AuthContext, grant_id: int) -> SupportAccessGrant:
    grant = session.scalar(
        select(SupportAccessGrant)
        .where(
            SupportAccessGrant.organization_id == context.organization_id,
            SupportAccessGrant.id == grant_id,
        )
        .execution_options(populate_existing=True)
    )
    if grant is None:
        raise NotFound("Support grant not found.")
    return grant


@authority_operation
@guarded("support_grant.revoke")
def revoke_support(session: Session, context: AuthContext, *, grant_id: int) -> SupportAccessGrant:
    context = _customer(context)
    with service_transaction(session):
        lock_organization(session, context.organization_id, exclusive=True)
        resolve(session, context).require("support_grant.authorize")
        grant = _own_grant(session, context, grant_id)
        if grant.status != ACTIVE:
            raise Conflict("The grant is already revoked.")
        # Query first: a query would flush a half-updated row.
        now = session.scalar(select(UTC_NOW))
        revoker = _membership_id(session, context)
        grant.status = "REVOKED"
        grant.revoked_at = now
        grant.revoked_by_membership_id = revoker
        _record(session, context, grant, "support_grant.revoked", {"status": "REVOKED"})
    return grant


@guarded("support_grant.list")
def list_support_grants(
    session: Session, context: AuthContext
) -> list[tuple[SupportAccessGrant, frozenset[str]]]:
    """Every grant this organization has made, with its actions. Customer-visible."""
    context = _customer(context)
    resolve(session, context).require("support_grant.view")
    grants = session.scalars(
        select(SupportAccessGrant)
        .where(SupportAccessGrant.organization_id == context.organization_id)
        .order_by(SupportAccessGrant.id)
    ).all()
    actions: dict[int, set[str]] = {}
    for grant_id, code in session.execute(
        select(SupportAccessGrantAction.grant_id, Permission.code)
        .join(Permission, Permission.id == SupportAccessGrantAction.permission_id)
        .where(SupportAccessGrantAction.organization_id == context.organization_id)
    ):
        actions.setdefault(grant_id, set()).add(code)
    return [(grant, frozenset(actions.get(grant.id, ()))) for grant in grants]
