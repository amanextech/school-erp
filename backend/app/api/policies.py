"""REST endpoints for typed policies, School settings, and approval policy rules."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import (
    bind_workspace_context_header,
    require_authenticated_session,
    require_csrf,
    require_session_token,
)
from app.api.policy_schemas import (
    ApprovalPolicyRuleActionIn,
    ApprovalPolicyRuleCreateIn,
    ApprovalPolicyRuleListOut,
    ApprovalPolicyRuleOut,
    ApprovalRuleCandidateOut,
    ApprovalRuleResolutionOut,
    EffectivePolicyOut,
    EffectiveSettingsOut,
    PolicyDefinitionListOut,
    PolicyVersionActionIn,
    PolicyVersionCreateIn,
    PolicyVersionListOut,
    PolicyVersionOut,
    PolicyVersionUpdateIn,
    SchoolSettingListOut,
    SchoolSettingOut,
    SchoolSettingRetireIn,
    SchoolSettingUpsertIn,
)
from app.approvals import service as approvals_service
from app.authn.models import AuthSession
from app.authz.context import AuthContext, ScopeType
from app.db.session import get_session
from app.db.transaction import service_transaction
from app.errors import InvalidInput
from app.organizations._guards import require_active_tenant_user
from app.policies import service as policy_service

router = APIRouter(
    prefix="/organizations/{organization_id}",
    tags=["policies"],
    dependencies=[
        Depends(require_session_token),
        Depends(require_csrf),
        Depends(bind_workspace_context_header),
    ],
)


def _ctx(session: Session, auth_session: AuthSession, organization_id: int, action: str) -> AuthContext:
    return require_active_tenant_user(
        session,
        auth_session.user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators use a support grant, not tenant policy administration.",
        correlation_id=str(uuid.uuid4()),
    )


def _scope(raw: str) -> ScopeType:
    try:
        return ScopeType(raw.strip().upper())
    except ValueError as err:
        raise InvalidInput("scope_type must be TENANT or SCHOOL.") from err


@router.get("/policy-definitions", response_model=PolicyDefinitionListOut)
def list_policy_definitions(
    organization_id: int,
    category: str | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PolicyDefinitionListOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.view")
    items = policy_service.list_policy_definitions(session, ctx, organization_id, category=category)
    return PolicyDefinitionListOut(items=items)


@router.get("/policies", response_model=PolicyVersionListOut)
def list_policies(
    organization_id: int,
    policy_code: str | None = Query(default=None),
    scope_type: str | None = Query(default=None),
    school_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PolicyVersionListOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.view")
    items = policy_service.list_policy_versions(
        session,
        ctx,
        organization_id,
        policy_code=policy_code,
        scope_type=_scope(scope_type) if scope_type is not None else None,
        school_id=school_id,
        status=status_filter,
    )
    return PolicyVersionListOut(items=items)


@router.post("/policies", response_model=PolicyVersionOut, status_code=status.HTTP_201_CREATED)
def create_policy(
    organization_id: int,
    payload: PolicyVersionCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PolicyVersionOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.manage")
    with service_transaction(session):
        return policy_service.create_policy_version(
            session,
            ctx,
            organization_id,
            policy_code=payload.policy_code,
            scope_type=_scope(payload.scope_type),
            school_id=payload.school_id,
            value_json=payload.value_json,
            is_mandatory=payload.is_mandatory,
            allow_school_override=payload.allow_school_override,
            legal_jurisdiction=payload.legal_jurisdiction,
            legal_applicability=payload.legal_applicability,
            legal_source_ref=payload.legal_source_ref,
            legal_verification_status=payload.legal_verification_status,
            change_reason=payload.change_reason,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
        )


@router.patch("/policies/{version_id}", response_model=PolicyVersionOut)
def update_policy(
    organization_id: int,
    version_id: int,
    payload: PolicyVersionUpdateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PolicyVersionOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.manage")
    with service_transaction(session):
        return policy_service.update_policy_version(
            session,
            ctx,
            organization_id,
            version_id,
            expected_row_version=payload.expected_row_version,
            value_json=payload.value_json,
            is_mandatory=payload.is_mandatory,
            allow_school_override=payload.allow_school_override,
            legal_jurisdiction=payload.legal_jurisdiction,
            legal_applicability=payload.legal_applicability,
            legal_source_ref=payload.legal_source_ref,
            legal_verification_status=payload.legal_verification_status,
            change_reason=payload.change_reason,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            clear_effective_to=payload.clear_effective_to,
        )


@router.post("/policies/{version_id}/activate", response_model=PolicyVersionOut)
def activate_policy(
    organization_id: int,
    version_id: int,
    payload: PolicyVersionActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PolicyVersionOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.manage")
    with service_transaction(session):
        return policy_service.activate_policy_version(
            session,
            ctx,
            organization_id,
            version_id,
            expected_row_version=payload.expected_row_version,
        )


@router.post("/policies/{version_id}/retire", response_model=PolicyVersionOut)
def retire_policy(
    organization_id: int,
    version_id: int,
    payload: PolicyVersionActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> PolicyVersionOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.manage")
    with service_transaction(session):
        return policy_service.retire_policy_version(
            session,
            ctx,
            organization_id,
            version_id,
            expected_row_version=payload.expected_row_version,
            reason=payload.reason,
        )


@router.get("/policies/resolve", response_model=EffectivePolicyOut)
def resolve_policy(
    organization_id: int,
    policy_code: str = Query(min_length=1),
    school_id: int | None = Query(default=None),
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EffectivePolicyOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.view")
    return EffectivePolicyOut(
        **policy_service.resolve_effective_policy(
            session, ctx, organization_id, policy_code=policy_code, school_id=school_id, as_of=as_of
        )
    )


@router.get("/school-settings", response_model=SchoolSettingListOut)
def list_school_settings(
    organization_id: int,
    setting_key: str | None = Query(default=None),
    scope_type: str | None = Query(default=None),
    school_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolSettingListOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.view")
    items = policy_service.list_school_settings(
        session,
        ctx,
        organization_id,
        setting_key=setting_key,
        scope_type=_scope(scope_type) if scope_type is not None else None,
        school_id=school_id,
        status=status_filter,
    )
    return SchoolSettingListOut(items=items)


@router.post("/school-settings", response_model=SchoolSettingOut, status_code=status.HTTP_201_CREATED)
def upsert_school_setting(
    organization_id: int,
    payload: SchoolSettingUpsertIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolSettingOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.manage")
    with service_transaction(session):
        return policy_service.upsert_school_setting(
            session,
            ctx,
            organization_id,
            setting_key=payload.setting_key,
            scope_type=_scope(payload.scope_type),
            school_id=payload.school_id,
            value_json=payload.value_json,
            allow_school_override=payload.allow_school_override,
            effective_from=payload.effective_from,
            effective_to=payload.effective_to,
            change_reason=payload.change_reason,
            setting_id=payload.setting_id,
            expected_row_version=payload.expected_row_version,
        )


@router.post("/school-settings/{setting_id}/retire", response_model=SchoolSettingOut)
def retire_school_setting(
    organization_id: int,
    setting_id: int,
    payload: SchoolSettingRetireIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> SchoolSettingOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.manage")
    with service_transaction(session):
        return policy_service.retire_school_setting(
            session,
            ctx,
            organization_id,
            setting_id,
            expected_row_version=payload.expected_row_version,
            change_reason=payload.change_reason,
        )


@router.get("/school-settings/resolve", response_model=EffectiveSettingsOut)
def resolve_school_settings(
    organization_id: int,
    school_id: int | None = Query(default=None),
    as_of: date | None = Query(default=None),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> EffectiveSettingsOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.view")
    return EffectiveSettingsOut(
        **policy_service.resolve_effective_settings(
            session, ctx, organization_id, school_id=school_id, as_of=as_of
        )
    )


@router.get("/approval-policy-rules", response_model=ApprovalPolicyRuleListOut)
def list_approval_policy_rules(
    organization_id: int,
    scope_type: str | None = Query(default=None),
    school_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalPolicyRuleListOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.view")
    items = approvals_service.list_approval_policy_rules(
        session,
        ctx,
        scope=_scope(scope_type) if scope_type is not None else None,
        school_id=school_id,
        status=status_filter,
    )
    return ApprovalPolicyRuleListOut(items=items)


@router.post(
    "/approval-policy-rules",
    response_model=ApprovalPolicyRuleOut,
    status_code=status.HTTP_201_CREATED,
)
def create_approval_policy_rule(
    organization_id: int,
    payload: ApprovalPolicyRuleCreateIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalPolicyRuleOut:
    ctx = _ctx(session, auth_session, organization_id, "approval_policy.manage")
    return approvals_service.create_approval_policy_rule(
        session,
        ctx,
        scope=_scope(payload.scope_type),
        school_id=payload.school_id,
        rule_code=payload.rule_code,
        target_kind=payload.target_kind,
        action_code=payload.action_code,
        create_permission=payload.create_permission,
        approve_permission=payload.approve_permission,
        required_steps=payload.required_steps,
        allow_delegation=payload.allow_delegation,
        threshold_json=payload.threshold_json,
        validity_hours=payload.validity_hours,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        change_reason=payload.change_reason,
        is_mandatory=payload.is_mandatory,
    )


@router.get("/approval-policy-rules/resolve", response_model=ApprovalRuleResolutionOut)
def resolve_approval_policy_rule(
    organization_id: int,
    rule_code: str = Query(min_length=1, max_length=64),
    target_kind: str = Query(min_length=1, max_length=64),
    action_code: str = Query(min_length=1, max_length=64),
    school_id: int | None = Query(default=None),
    as_of: date | None = Query(default=None),
    planned_capacity: int | None = Query(default=None, ge=0),
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalRuleResolutionOut:
    ctx = _ctx(session, auth_session, organization_id, "policy.view")
    metrics = {"planned_capacity": planned_capacity} if planned_capacity is not None else None
    result = approvals_service.explain_approval_rule(
        session,
        ctx,
        rule_code=rule_code,
        target_kind=target_kind,
        action_code=action_code,
        school_id=school_id,
        as_of=as_of,
        metrics=metrics,
    )
    return ApprovalRuleResolutionOut(
        as_of=result.as_of,
        governing_tier=result.tier,
        governing_rule=None if result.rule is None else ApprovalPolicyRuleOut.model_validate(result.rule),
        considered=[
            ApprovalRuleCandidateOut(tier=tier, rule=ApprovalPolicyRuleOut.model_validate(rule))
            for rule, tier in result.considered
        ],
        evaluated_metrics=result.evaluated_metrics,
    )


@router.post("/approval-policy-rules/{rule_id}/activate", response_model=ApprovalPolicyRuleOut)
def activate_approval_policy_rule(
    organization_id: int,
    rule_id: int,
    payload: ApprovalPolicyRuleActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalPolicyRuleOut:
    ctx = _ctx(session, auth_session, organization_id, "approval_policy.manage")
    return approvals_service.activate_approval_policy_rule(
        session,
        ctx,
        rule_id=rule_id,
        expected_row_version=payload.expected_row_version,
    )


@router.post("/approval-policy-rules/{rule_id}/retire", response_model=ApprovalPolicyRuleOut)
def retire_approval_policy_rule(
    organization_id: int,
    rule_id: int,
    payload: ApprovalPolicyRuleActionIn,
    auth_session: AuthSession = Depends(require_authenticated_session),
    session: Session = Depends(get_session),
) -> ApprovalPolicyRuleOut:
    if not payload.change_reason or not payload.change_reason.strip():
        raise InvalidInput("change_reason is required.")
    ctx = _ctx(session, auth_session, organization_id, "approval_policy.manage")
    return approvals_service.retire_approval_policy_rule(
        session,
        ctx,
        rule_id=rule_id,
        expected_row_version=payload.expected_row_version,
        change_reason=payload.change_reason,
    )
