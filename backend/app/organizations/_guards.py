"""Shared tenant-boundary guards for organization administration services."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import current_session_id, current_workspace_token
from app.audit.denials import record_refusal
from app.authz.context import AuthContext, ScopeType
from app.authz.models import OrganizationMembership
from app.authz.workspaces import has_ambiguous_multi_school_scope, resolve_workspace_context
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
    """Verify non-operator, active membership, ACTIVE organization, and workspace context."""
    ws_token = current_workspace_token()
    sess_id = current_session_id()
    resolved_ctx: AuthContext | None = None
    ambiguous = False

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
        if not is_operator and org_row is not None and org_row[1] == ACTIVE:
            if ws_token is not None:
                if sess_id is None:
                    raise AccessDenied(
                        "Workspace context requires an authenticated session.",
                        reason="WORKSPACE_CONTEXT_INVALID",
                    )
                resolved_ctx = resolve_workspace_context(
                    session,
                    token=ws_token,
                    session_id=sess_id,
                    user_id=user_id,
                    organization_id=organization_id,
                    correlation_id=correlation_id,
                )
            else:
                ambiguous = has_ambiguous_multi_school_scope(
                    session, user_id=user_id, organization_id=organization_id
                )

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
    if ambiguous:
        record_refusal(session, ctx, action_code, "WORKSPACE_CONTEXT_REQUIRED")
        raise AccessDenied(
            "Select a School workspace context before accessing this resource.",
            reason="WORKSPACE_CONTEXT_REQUIRED",
        )
    return resolved_ctx if resolved_ctx is not None else ctx
