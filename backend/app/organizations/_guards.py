"""Shared tenant-boundary guards for organization administration services."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.denials import record_refusal
from app.authz.context import AuthContext, ScopeType
from app.authz.models import OrganizationMembership
from app.errors import AccessDenied
from app.organizations.models import ACTIVE, Organization
from app.platform.models import PlatformOperator


def require_active_tenant_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    action_code: str,
    platform_message: str,
    correlation_id: str | None = None,
) -> AuthContext:
    """Verify non-operator, active membership, and ACTIVE organization before acting."""
    with session.begin():
        is_operator = (
            session.scalar(select(PlatformOperator.id).where(PlatformOperator.user_id == user_id))
            is not None
        )
        org_row = session.execute(
            select(OrganizationMembership.id, Organization.status)
            .join(Organization, Organization.id == OrganizationMembership.organization_id)
            .where(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.membership_status == ACTIVE,
            )
            .limit(1)
        ).one_or_none()

    if is_operator:
        record_refusal(session, None, action_code, "PLATFORM_FORBIDDEN")
        raise AccessDenied(platform_message)

    ctx_kwargs: dict[str, Any] = {
        "actor_user_id": user_id,
        "organization_id": organization_id,
        "scope": ScopeType.TENANT,
    }
    if correlation_id:
        ctx_kwargs["correlation_id"] = correlation_id
    ctx = AuthContext(**ctx_kwargs)

    if org_row is None:
        record_refusal(session, ctx, action_code, "NOT_PERMITTED")
        raise AccessDenied("Not permitted.")
    if org_row[1] != ACTIVE:
        record_refusal(session, ctx, action_code, "ORGANIZATION_INACTIVE")
        raise AccessDenied("Organization is not active.")
    return ctx
