"""HTTP API for centralized module catalogue and institutional entitlements (RBAC-025).

Platform Operator routes live under ``/platform/...``.
Institutional read-only visibility lives under ``/organizations/{organization_id}/module-entitlements``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.authn.models import AuthSession
from app.authz.context import PlatformContext
from app.db.session import get_authority_session, get_session
from app.entitlements import service as ent_service
from app.entitlements.catalogue import MODULE_CATALOGUE
from app.organizations._guards import require_active_tenant_user
from app.platform.models import OWNER
from app.platform.service import require_platform_role

platform_router = APIRouter(
    prefix="/platform",
    tags=["platform-entitlements"],
    dependencies=[Depends(require_session_token), Depends(require_csrf)],
)

tenant_router = APIRouter(
    prefix="/organizations",
    tags=["module-entitlements"],
    dependencies=[
        Depends(require_authenticated_session),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
    ],
)


def _platform_ctx(auth_session: AuthSession) -> PlatformContext:
    return PlatformContext(actor_user_id=auth_session.user_id, correlation_id=str(uuid.uuid4()))


class EntitlementGrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    module_code: str = Field(min_length=2, max_length=64)
    scope_type: Literal["TENANT", "SCHOOL"]
    school_id: int | None = Field(default=None, ge=1)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    reason: str = Field(min_length=1, max_length=500)


class EntitlementAmendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    ends_at: datetime | None = None
    clear_ends_at: bool = False
    reason: str = Field(min_length=1, max_length=500)


class EntitlementRevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_row_version: int = Field(ge=1)
    target_status: Literal["REVOKED", "RESTRICTED"] = "REVOKED"
    reason: str = Field(min_length=1, max_length=500)


@platform_router.get("/modules")
def list_modules_endpoint(
    auth_session: AuthSession = Depends(require_session_token),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _platform_ctx(auth_session)
    with session.begin():
        require_platform_role(session, ctx, (OWNER,))
    return {
        "items": [
            {
                "module_code": m.module_code,
                "display_name": m.display_name,
                "description": m.description,
                "is_mandatory": m.is_mandatory,
                "commercial_package_code": m.commercial_package_code,
            }
            for m in MODULE_CATALOGUE
        ],
        "total": len(MODULE_CATALOGUE),
    }


@platform_router.get("/organizations/{organization_id}/entitlements")
def list_entitlements_endpoint(
    organization_id: int,
    module_code: str | None = Query(default=None, max_length=64),
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_session_token),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    ctx = _platform_ctx(auth_session)
    with session.begin():
        items = ent_service.list_entitlements(
            session, ctx, organization_id=organization_id, module_code=module_code, school_id=school_id
        )
    return {"items": items, "total": len(items)}


@platform_router.post(
    "/organizations/{organization_id}/entitlements",
    status_code=status.HTTP_201_CREATED,
)
def grant_entitlement_endpoint(
    organization_id: int,
    payload: EntitlementGrantIn,
    auth_session: AuthSession = Depends(require_session_token),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    return ent_service.grant_entitlement(
        authority_session,
        _platform_ctx(auth_session),
        organization_id=organization_id,
        module_code=payload.module_code,
        scope_type=payload.scope_type,
        school_id=payload.school_id,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        reason=payload.reason,
    )


@platform_router.patch("/organizations/{organization_id}/entitlements/{entitlement_id}")
def amend_entitlement_endpoint(
    organization_id: int,
    entitlement_id: int,
    payload: EntitlementAmendIn,
    auth_session: AuthSession = Depends(require_session_token),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    return ent_service.amend_entitlement(
        authority_session,
        _platform_ctx(auth_session),
        organization_id=organization_id,
        entitlement_id=entitlement_id,
        expected_row_version=payload.expected_row_version,
        ends_at=payload.ends_at,
        clear_ends_at=payload.clear_ends_at,
        reason=payload.reason,
    )


@platform_router.post("/organizations/{organization_id}/entitlements/{entitlement_id}/revoke")
def revoke_entitlement_endpoint(
    organization_id: int,
    entitlement_id: int,
    payload: EntitlementRevokeIn,
    auth_session: AuthSession = Depends(require_session_token),
    authority_session: Session = Depends(get_authority_session),
) -> dict[str, Any]:
    return ent_service.revoke_entitlement(
        authority_session,
        _platform_ctx(auth_session),
        organization_id=organization_id,
        entitlement_id=entitlement_id,
        expected_row_version=payload.expected_row_version,
        target_status=payload.target_status,
        reason=payload.reason,
    )


@tenant_router.get("/{organization_id}/module-entitlements")
def get_institution_entitlements_endpoint(
    organization_id: int,
    school_id: int | None = Query(default=None, ge=1),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    from app.authz.access import resolve
    from app.errors import AccessDenied
    from app.organizations.school_scope import enforce_school_context

    ctx = require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code="module_entitlement.list",
        platform_message="Use /platform/organizations/{id}/entitlements for platform administration.",
        correlation_id=str(uuid.uuid4()),
    )
    with session.begin():
        access = resolve(session, ctx)
        if school_id is not None:
            enforce_school_context(ctx, school_id)
            if not access.allows("school.view", school_id):
                raise AccessDenied("Not permitted.")
        elif "organization.view" not in access.tenant and not access.tenant:
            raise AccessDenied("Not permitted.")
        items = ent_service.get_institution_module_statuses(
            session, organization_id, school_id=school_id
        )
    return {"items": items, "total": len(items)}
