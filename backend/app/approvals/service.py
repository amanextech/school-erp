"""Shared approval authority and separation-of-duties service (TRUST-013)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import security_change, tenant_event
from app.approvals.policy import ApprovalPolicy, get_policy
from app.approvals.models import (
    APPROVED,
    APPROVAL_STATUSES,
    CANCELLED,
    EXECUTED,
    EXPIRED,
    PENDING,
    REJECTED,
    ApprovalDecision,
    ApprovalPolicyRule,
    ApprovalRequest,
)
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.authz.permissions import ALL as PERMISSIONS, RESERVED_GOVERNANCE
from app.db.columns import UTC_NOW
from app.db.transaction import service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import ACTIVE, School
from app.validation import instant_value, text_value


def _tenant_user(context: object) -> AuthContext:
    if type(context) is not AuthContext:
        raise AccessDenied("An authenticated tenant user context is required.")
    return context


def _uuid_str(value: str | None) -> str:
    if value is None:
        return str(uuid.uuid4())
    try:
        return str(uuid.UUID(value))
    except (TypeError, ValueError, AttributeError) as error:
        raise InvalidInput("correlation_id must be a UUID.") from error


def _require_active(org) -> None:
    if org.status != ACTIVE:
        raise Conflict("The organization is not active.")


_DISCRIMINATOR_RE = __import__("re").compile(r"^[A-Z][A-Z0-9_]{0,63}$")

# Target kinds whose approval rules must require a specific protected permission (F-03).
PINNED_APPROVE_PERMISSIONS: dict[tuple[str, str], str] = {
    ("CAPACITY_PLAN", "APPROVE"): "academic_capacity.approve",
}


def canonical_discriminator(value: object, field: str) -> str:
    """Upper-case, trimmed, ASCII identifier for approval rule discriminators (NR-03)."""
    clean = text_value(value, field, 64).upper()
    if not _DISCRIMINATOR_RE.fullmatch(clean):
        raise InvalidInput(f"{field} must be an identifier of letters, digits and underscores.")
    return clean


SUPPORTED_THRESHOLD_METRICS = frozenset({"planned_capacity"})
SUPPORTED_THRESHOLD_OPERATORS = frozenset({"GT", "GTE", "LT", "LTE", "BETWEEN"})


def validate_threshold_spec(
    threshold_json: dict[str, Any] | None,
    *,
    target_kind: str,
    action_code: str,
) -> dict[str, Any] | None:
    """Validate a typed approval threshold spec (SCH-014-EXT-001).

    Only strict numeric comparisons on approved metrics are accepted; arbitrary expressions are refused.
    """
    if threshold_json is None:
        return None
    if (target_kind.upper(), action_code.upper()) != ("CAPACITY_PLAN", "APPROVE"):
        raise InvalidInput(
            "Threshold-based approval routing is supported only for CAPACITY_PLAN / APPROVE."
        )
    if not isinstance(threshold_json, dict):
        raise InvalidInput("threshold_json must be a JSON object.")
    allowed_keys = {"metric", "operator", "value", "upper_value"}
    unknown = set(threshold_json.keys()) - allowed_keys
    if unknown:
        raise InvalidInput(f"Unsupported threshold_json keys: {', '.join(sorted(unknown))}.")
    metric = threshold_json.get("metric")
    operator = threshold_json.get("operator")
    value = threshold_json.get("value")
    upper_value = threshold_json.get("upper_value")
    if metric not in SUPPORTED_THRESHOLD_METRICS:
        raise InvalidInput(
            f"Unsupported threshold metric {metric!r}; supported: {', '.join(sorted(SUPPORTED_THRESHOLD_METRICS))}."
        )
    if operator not in SUPPORTED_THRESHOLD_OPERATORS:
        raise InvalidInput(
            f"Unsupported threshold operator {operator!r}; supported: {', '.join(sorted(SUPPORTED_THRESHOLD_OPERATORS))}."
        )
    if type(value) is not int or value < 0:
        raise InvalidInput("Threshold value must be a non-negative integer.")
    if operator == "LT" and value == 0:
        raise InvalidInput("Threshold value for LT must be >= 1.")
    if operator == "BETWEEN":
        if type(upper_value) is not int or upper_value < value:
            raise InvalidInput("BETWEEN threshold requires integer upper_value >= value.")
        return {"metric": metric, "operator": operator, "value": value, "upper_value": upper_value}
    if upper_value is not None:
        raise InvalidInput("upper_value is only allowed when operator is BETWEEN.")
    return {"metric": metric, "operator": operator, "value": value}


def _threshold_interval(spec: dict[str, Any]) -> tuple[int, int | None]:
    """Convert a validated threshold spec into an inclusive integer interval [lo, hi] (None = +inf)."""
    op = spec["operator"]
    v = spec["value"]
    if op == "GT":
        return (v + 1, None)
    if op == "GTE":
        return (v, None)
    if op == "LT":
        return (0, v - 1)
    if op == "LTE":
        return (0, v)
    return (v, spec["upper_value"])


def _thresholds_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["metric"] != b["metric"]:
        return False
    lo_a, hi_a = _threshold_interval(a)
    lo_b, hi_b = _threshold_interval(b)
    if hi_a is not None and hi_a < lo_b:
        return False
    if hi_b is not None and hi_b < lo_a:
        return False
    return True


def _evaluate_threshold(spec: dict[str, Any], metric_value: int) -> bool:
    op = spec["operator"]
    v = spec["value"]
    if op == "GT":
        return metric_value > v
    if op == "GTE":
        return metric_value >= v
    if op == "LT":
        return metric_value < v
    if op == "LTE":
        return metric_value <= v
    return v <= metric_value <= spec["upper_value"]


def assert_rule_supported(rule: ApprovalPolicyRule) -> None:
    """F-16 use-time guard: a persisted rule with unsupported configuration never operates.

    Multi-step and delegation routing are not implemented; a rule carrying them is refused rather
    than silently treated as a single-step rule. Threshold routing is allowed only when it matches
    the strict typed schema. The pinned approve permission is re-checked at use (F-03).
    """
    if rule.required_steps != 1:
        raise Conflict(
            "The governing approval rule uses unsupported multi-step "
            "configuration and cannot be applied; retire or replace it."
        )
    if rule.threshold_json is not None:
        try:
            validate_threshold_spec(
                rule.threshold_json,
                target_kind=rule.target_kind,
                action_code=rule.action_code,
            )
        except InvalidInput as err:
            raise Conflict(
                f"The governing approval rule uses an invalid threshold configuration: {err}"
            ) from err
    pinned = PINNED_APPROVE_PERMISSIONS.get((rule.target_kind.upper(), rule.action_code.upper()))
    if pinned is not None and rule.approve_permission != pinned:
        raise Conflict("The governing approval rule does not require the protected approval permission.")


# Precedence tiers for configured approval rules (decision 004-D-04), strongest first:
# a mandatory Trust rule, then a School rule, then an ordinary Trust rule. Within a tier the later
# effective_from and then the higher id wins; activation already forbids overlapping rules of one
# scope and request type, so ties arise only across tiers.
TIER_MANDATORY_TRUST = "MANDATORY_TRUST"
TIER_SCHOOL = "SCHOOL"
TIER_TRUST = "TRUST"
_TIER_RANK = {TIER_MANDATORY_TRUST: 0, TIER_SCHOOL: 1, TIER_TRUST: 2}


def rule_tier(rule: ApprovalPolicyRule) -> str:
    if rule.scope_type == ScopeType.SCHOOL.value:
        return TIER_SCHOOL
    return TIER_MANDATORY_TRUST if rule.is_mandatory else TIER_TRUST


@dataclass(frozen=True)
class RuleResolution:
    """The governing rule for one request type on one date, with everything it displaced."""

    rule: ApprovalPolicyRule | None
    tier: str | None
    as_of: date
    considered: tuple[tuple[ApprovalPolicyRule, str], ...]  # strongest first
    evaluated_metrics: dict[str, int] | None = None


def resolve_governing_rule(
    session: Session,
    organization_id: int,
    *,
    rule_code: str | None,
    target_kind: str,
    action_code: str,
    scope: ScopeType,
    school_id: int | None,
    as_of: date | None = None,
    metrics: dict[str, int] | None = None,
) -> RuleResolution:
    """Deterministically choose the one configured rule that governs a request (004-D-04).

    Only ACTIVE rules in effect on ``as_of`` (the School's local date by default) are candidates:
    Trust rules, and the School's own rules for a School request. A mandatory Trust rule beats any
    School rule, so a School can never bypass, weaken or disable it; a School rule beats an
    ordinary Trust rule (a permitted override). Within a tier, a matching typed threshold rule
    beats an unconditioned fallback rule. Past requests are never re-resolved.
    """
    from app.policies.service import _resolve_local_today

    on = as_of or _resolve_local_today(session, organization_id, school_id)
    rows = session.scalars(
        select(ApprovalPolicyRule).where(
            ApprovalPolicyRule.organization_id == organization_id,
            *([ApprovalPolicyRule.rule_code == rule_code] if rule_code is not None else []),
            ApprovalPolicyRule.target_kind == target_kind,
            ApprovalPolicyRule.action_code == action_code,
            ApprovalPolicyRule.status == "ACTIVE",
            ApprovalPolicyRule.effective_from <= on,
            or_(ApprovalPolicyRule.effective_to.is_(None), ApprovalPolicyRule.effective_to > on),
            or_(
                ApprovalPolicyRule.scope_type == ScopeType.TENANT.value,
                and_(
                    ApprovalPolicyRule.scope_type == ScopeType.SCHOOL.value,
                    ApprovalPolicyRule.school_id == school_id,
                    scope is ScopeType.SCHOOL,
                ),
            ),
        )
    ).all()
    ranked = sorted(
        rows,
        key=lambda r: (_TIER_RANK[rule_tier(r)], -r.effective_from.toordinal(), -r.id),
    )
    considered = tuple((r, rule_tier(r)) for r in ranked)
    if not ranked:
        return RuleResolution(None, None, on, considered, evaluated_metrics=metrics)

    # Evaluate tier by tier (MANDATORY_TRUST -> SCHOOL -> TRUST).
    for tier_name in (TIER_MANDATORY_TRUST, TIER_SCHOOL, TIER_TRUST):
        tier_rules = [r for r in ranked if rule_tier(r) == tier_name]
        if not tier_rules:
            continue
        threshold_rules = [r for r in tier_rules if r.threshold_json is not None]
        fallback_rules = [r for r in tier_rules if r.threshold_json is None]
        if threshold_rules:
            matched: list[ApprovalPolicyRule] = []
            for tr in threshold_rules:
                spec = validate_threshold_spec(
                    tr.threshold_json, target_kind=tr.target_kind, action_code=tr.action_code
                )
                assert spec is not None
                metric_name = spec["metric"]
                if metrics is None or metric_name not in metrics:
                    raise Conflict(
                        f"Approval rule '{tr.rule_code}' requires metric '{metric_name}' for evaluation."
                    )
                val = metrics[metric_name]
                if type(val) is not int or val < 0:
                    raise Conflict(f"Metric '{metric_name}' must be a non-negative integer.")
                if _evaluate_threshold(spec, val):
                    matched.append(tr)
            if len(matched) > 1:
                raise Conflict(
                    "More than one threshold approval rule of the same strength matches this value; "
                    "retire or adjust overlapping rules."
                )
            if len(matched) == 1:
                return RuleResolution(matched[0], tier_name, on, considered, evaluated_metrics=metrics)
            if len(fallback_rules) > 1:
                raise Conflict(
                    "More than one fallback approval rule of the same strength is in force; "
                    "retire or re-date the extra rule."
                )
            if len(fallback_rules) == 1:
                return RuleResolution(fallback_rules[0], tier_name, on, considered, evaluated_metrics=metrics)
            # No threshold or fallback matched at this tier; check next tier.
            continue
        return RuleResolution(fallback_rules[0], tier_name, on, considered, evaluated_metrics=metrics)

    return RuleResolution(None, None, on, considered, evaluated_metrics=metrics)


def rule_applies_on(rule: ApprovalPolicyRule, on: date) -> bool:
    return rule.effective_from <= on and (rule.effective_to is None or rule.effective_to > on)


def rule_is_displaced(
    session: Session, rule: ApprovalPolicyRule, school_id: int | None, on: date
) -> bool:
    """True if a stronger rule with no threshold always governs instead of ``rule`` at this School
    (``None``: Trust requests). Value-dependent displacement is judged per request."""
    pinned = (rule.target_kind.upper(), rule.action_code.upper()) in PINNED_APPROVE_PERMISSIONS
    peers = session.scalars(
        select(ApprovalPolicyRule).where(
            ApprovalPolicyRule.organization_id == rule.organization_id,
            ApprovalPolicyRule.target_kind == rule.target_kind,
            ApprovalPolicyRule.action_code == rule.action_code,
            ApprovalPolicyRule.status == "ACTIVE",
            *([] if pinned else [ApprovalPolicyRule.rule_code == rule.rule_code]),
            or_(
                ApprovalPolicyRule.scope_type == ScopeType.TENANT.value,
                ApprovalPolicyRule.school_id == school_id,
            ),
        )
    ).all()
    return any(
        peer.threshold_json is None
        and rule_applies_on(peer, on)
        and _TIER_RANK[rule_tier(peer)] < _TIER_RANK[rule_tier(rule)]
        for peer in peers
    )


def rule_still_governs(session: Session, req: ApprovalRequest, *, lock: bool = False) -> bool:
    """True if the request's own rule is still the one that governs it today."""
    if req.policy_rule_id is None:
        return False
    pinned = (req.target_kind.upper(), req.requested_action.upper()) in PINNED_APPROVE_PERMISSIONS
    metrics = None
    if req.target_kind == "CAPACITY_PLAN" and req.target_id is not None:
        from app.academics.planning_models import AcademicCapacityPlan

        planned = session.scalar(
            select(AcademicCapacityPlan.planned_capacity).where(
                AcademicCapacityPlan.organization_id == req.organization_id,
                AcademicCapacityPlan.school_id == req.school_id,
                AcademicCapacityPlan.id == req.target_id,
            )
        )
        if planned is not None:
            metrics = {"planned_capacity": planned}
    try:
        governing = resolve_governing_rule(
            session,
            req.organization_id,
            rule_code=None if pinned else req.request_type,
            target_kind=req.target_kind,
            action_code=req.requested_action,
            scope=ScopeType(req.scope_type),
            school_id=req.school_id,
            metrics=metrics,
        ).rule
    except Conflict:  # ambiguous or unevaluable rules: nothing can be said to govern
        return False
    if governing is None or governing.id != req.policy_rule_id:
        return False
    if not lock:
        return True
    # A shared lock orders this decision against a concurrent retirement of the rule.
    status = session.scalar(
        select(ApprovalPolicyRule.status)
        .where(ApprovalPolicyRule.id == req.policy_rule_id)
        .with_for_update(read=True)
    )
    return status == ACTIVE


def delegated_authority(session: Session, context: AuthContext, req: ApprovalRequest) -> int | None:
    """The approval delegation under which the actor may act on ``req``, or ``None``.

    Whether the rule still governs is asked separately (``rule_still_governs``).
    """
    if req.policy_rule_id is None or req.requested_by_user_id == context.actor_user_id:
        return None
    rule = session.get(ApprovalPolicyRule, req.policy_rule_id, populate_existing=True)
    if rule is None or rule.status != ACTIVE or not rule.allow_delegation:
        return None
    from app.authz.delegations import find_valid_approval_delegation

    return find_valid_approval_delegation(
        session,
        req.organization_id,
        context.actor_user_id,
        rule=rule,
        school_id=req.school_id,
        requester_user_id=req.requested_by_user_id,
    )


def _covered_by_delegation(session: Session, context: AuthContext, req: ApprovalRequest) -> bool:
    """May the actor read ``req`` because a delegation lets them act on it (or did)?"""
    if delegated_authority(session, context, req) is None:
        return False
    actionable = req.status == PENDING or (req.status == APPROVED and req.executed_at is None)
    if actionable:
        return rule_still_governs(session, req)
    return req.decided_by_user_id == context.actor_user_id


def _delegated_request_ids(session: Session, context: AuthContext, now: datetime) -> list[int]:
    from app.authz.models import OrganizationMembership, PermissionDelegation

    rule_ids = session.scalars(
        select(PermissionDelegation.approval_policy_rule_id)
        .join(
            OrganizationMembership,
            and_(
                OrganizationMembership.organization_id == PermissionDelegation.organization_id,
                OrganizationMembership.id == PermissionDelegation.recipient_membership_id,
            ),
        )
        .where(
            OrganizationMembership.organization_id == context.organization_id,
            OrganizationMembership.user_id == context.actor_user_id,
            PermissionDelegation.delegation_kind == "APPROVAL_AUTHORITY",
            PermissionDelegation.status == ACTIVE,
        )
    ).all()
    if not rule_ids:
        return []
    unexpired = or_(ApprovalRequest.expires_at.is_(None), ApprovalRequest.expires_at > now)
    rows = session.scalars(
        select(ApprovalRequest).where(
            ApprovalRequest.organization_id == context.organization_id,
            ApprovalRequest.policy_rule_id.in_(sorted(set(rule_ids))),
            or_(
                and_(ApprovalRequest.status == PENDING, unexpired),
                and_(
                    ApprovalRequest.status == APPROVED,
                    ApprovalRequest.executed_at.is_(None),
                    unexpired,
                ),
                ApprovalRequest.decided_by_user_id == context.actor_user_id,
            ),
        )
    ).all()
    return [
        r.id
        for r in rows
        if _in_context_scope(r, context) and _covered_by_delegation(session, context, r)
    ]


def _may_decide(
    session: Session,
    context: AuthContext,
    access,
    req: ApprovalRequest,
    now: datetime,
    organization_active: bool,
) -> bool:
    """What ``decide_approval_request`` would allow now. A hint for screens; it authorizes nothing."""
    if (
        not organization_active
        or effective_status(req, now) != PENDING
        or req.requested_by_user_id == context.actor_user_id
    ):
        return False
    if access.independent_allows(req.required_permission, req.school_id):
        return True
    return delegated_authority(session, context, req) is not None and rule_still_governs(session, req)


def _organization_active(session: Session, organization_id: int) -> bool:
    from app.organizations.models import Organization

    return session.scalar(select(Organization.status).where(Organization.id == organization_id)) == ACTIVE


@guarded("approval.request.create")
def create_approval_request(
    session: Session,
    context: AuthContext,
    *,
    request_type: str,
    target_kind: str,
    requested_action: str,
    reason: str,
    scope: ScopeType,
    school_id: int | None = None,
    target_id: int | None = None,
    payload: dict[str, Any] | None = None,
    expires_at: datetime | None = None,
    correlation_id: str | None = None,
) -> ApprovalRequest:
    """Create a scoped, idempotent approval request under a registered server policy.

    The approver permission, creator permission, scopes and maximum lifetime come from the
    policy for ``request_type``; the requester cannot supply or change them.
    """
    context = _tenant_user(context)
    if not isinstance(scope, ScopeType) or (scope is ScopeType.SCHOOL) != (school_id is not None):
        raise InvalidInput("SCHOOL scope requires school_id; TENANT scope takes none.")
    clean_type = text_value(request_type, "request_type", 64)
    clean_kind = text_value(target_kind, "target_kind", 64)
    clean_action = text_value(requested_action, "requested_action", 64)
    static_policy: ApprovalPolicy | None = None
    try:
        static_policy = get_policy(clean_type)
    except InvalidInput:
        static_policy = None
    if static_policy is not None:
        if clean_kind not in static_policy.target_kinds or clean_action not in static_policy.actions:
            raise InvalidInput("target_kind or requested_action is not allowed for this request_type.")
        if scope not in static_policy.scopes:
            raise InvalidInput("This request_type is not available at the requested scope.")
    clean_reason = text_value(reason, "reason", 500)
    corr_id = _uuid_str(correlation_id or context.correlation_id)
    clean_expires = None if expires_at is None else instant_value(expires_at, "expires_at")
    if payload is not None and not isinstance(payload, dict):
        raise InvalidInput("payload must be an object.")

    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=False)
        access = resolve(session, context)
        if org is None:
            raise AccessDenied("Not permitted.")
        _require_active(org)
        if static_policy is None:
            clean_kind = canonical_discriminator(clean_kind, "target_kind")
            clean_action = canonical_discriminator(clean_action, "requested_action")
            resolution = resolve_governing_rule(
                session,
                org.id,
                rule_code=clean_type,
                target_kind=clean_kind,
                action_code=clean_action,
                scope=scope,
                school_id=school_id,
            )
            rule = resolution.rule
            if rule is None:
                raise InvalidInput("Unknown or inactive approval request_type.")
            assert_rule_supported(rule)
            policy = ApprovalPolicy(
                request_type=rule.rule_code,
                target_kinds=frozenset({rule.target_kind}),
                actions=frozenset({rule.action_code}),
                scopes=frozenset({scope}),
                create_permission=rule.create_permission,
                approve_permission=rule.approve_permission,
                description=rule.change_reason,
                default_validity=timedelta(hours=rule.validity_hours),
                max_validity=timedelta(days=30),
            )
        else:
            policy = static_policy
            rule = None
            resolution = None
        access.require(policy.create_permission, school_id)
        if school_id is not None:
            school = session.scalar(
                select(School).where(
                    School.organization_id == org.id,
                    School.id == school_id,
                )
            )
            if school is None:
                raise NotFound("School not found.")
            if school.status != ACTIVE:
                raise Conflict("The school is not active.")

        prior = session.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.organization_id == org.id,
                ApprovalRequest.correlation_id == corr_id,
            )
        )
        if prior is not None:
            if (
                prior.requested_by_user_id != context.actor_user_id
                or prior.request_type != clean_type
                or prior.target_kind != clean_kind
                or prior.requested_action != clean_action
                or prior.scope_type != scope.value
                or prior.school_id != school_id
            ):
                raise Conflict("correlation_id was already used for a different approval request.")
            return prior

        now = session.scalar(select(UTC_NOW))
        if clean_expires is None:
            clean_expires = now + policy.default_validity
        elif clean_expires <= now:
            raise InvalidInput("expires_at must be in the future.")
        elif clean_expires > now + policy.max_validity:
            raise InvalidInput(
                f"expires_at is later than the {policy.max_validity.days} days this request allows."
            )

        req = ApprovalRequest(
            organization_id=org.id,
            scope_type=scope.value,
            school_id=school_id,
            request_type=clean_type,
            target_kind=clean_kind,
            target_id=target_id,
            requested_action=clean_action,
            payload_json=payload,
            reason=clean_reason,
            required_permission=policy.approve_permission,
            requested_by_user_id=context.actor_user_id,
            status=PENDING,
            expires_at=clean_expires,
            correlation_id=corr_id,
            policy_rule_id=None if rule is None else rule.id,
        )
        session.add(req)
        session.flush()
        tenant_event(
            session,
            context,
            "approval_request.created",
            req,
            changes={
                "request_type": clean_type,
                "target_kind": clean_kind,
                "requested_action": clean_action,
                "required_permission": policy.approve_permission,
                "scope_type": scope.value,
                "school_id": school_id,
                "policy_rule_id": None if rule is None else rule.id,
                "policy_rule_tier": None if resolution is None else resolution.tier,
                "displaced_rule_ids": []
                if resolution is None
                else [r.id for r, _ in resolution.considered[1:]],
            },
        )
        return req


def _expire(session: Session, context: AuthContext, req: ApprovalRequest) -> None:
    """Record, once, that a PENDING request ran out of time before any decision."""
    req.status = EXPIRED
    session.add(
        ApprovalDecision(
            organization_id=req.organization_id,
            approval_request_id=req.id,
            actor_user_id=context.actor_user_id,
            decision=EXPIRED,
            remarks="Expired before decision.",
        )
    )
    tenant_event(session, context, "approval_request.expired", req, changes={"status": EXPIRED})
    _sync_target(session, context, req)


def close_linked_request(
    session: Session,
    context: AuthContext,
    req: ApprovalRequest,
    *,
    rejected: bool,
    remarks: str | None,
    delegation_id: int | None = None,
) -> None:
    """F-20: the governed record left the approval path, so its request can no longer be used.

    Called inside the caller's transaction. An executed or already closed request is history and is
    left alone. An earlier APPROVED decision is never turned into a rejection: its decision rows and
    ``decided_*`` fields stay, and only the request's eligibility ends.
    """
    if req.executed_at is not None or req.status not in (PENDING, APPROVED):
        return
    now = session.scalar(select(UTC_NOW))
    if req.expires_at is not None and req.expires_at <= now:
        outcome = EXPIRED
    elif (
        rejected
        and req.status == PENDING
        and req.requested_by_user_id != context.actor_user_id  # no self-decision
    ):
        outcome = REJECTED
        req.decided_at = now
        req.decided_by_user_id = context.actor_user_id
        req.decision_remarks = (remarks or "").strip()[:500] or None
    else:
        outcome = CANCELLED
    previous = req.status
    req.status = outcome
    req.row_version += 1
    applied_delegation_id = delegation_id if outcome == REJECTED else None
    session.add(
        ApprovalDecision(
            organization_id=req.organization_id,
            approval_request_id=req.id,
            actor_user_id=context.actor_user_id,
            decision=outcome,
            remarks=(remarks or "").strip()[:500] or None,
            delegation_id=applied_delegation_id,
        )
    )
    audit_changes: dict[str, Any] = {"status": outcome, "previous_status": previous}
    if applied_delegation_id is not None:
        audit_changes["delegation_id"] = applied_delegation_id
    tenant_event(
        session,
        context,
        f"approval_request.{outcome.lower()}",
        req,
        changes=audit_changes,
    )


def record_execution(
    session: Session, context: AuthContext, req: ApprovalRequest, executed_at: datetime
) -> None:
    """The single execution record: request fields, decision history and audit."""
    req.executed_at = executed_at
    req.executed_by_user_id = context.actor_user_id
    req.row_version += 1
    session.add(
        ApprovalDecision(
            organization_id=req.organization_id,
            approval_request_id=req.id,
            actor_user_id=context.actor_user_id,
            decision=EXECUTED,
            remarks=None,
        )
    )
    tenant_event(session, context, "approval_request.executed", req, changes={"executed": True})


def _sync_target(session: Session, context: AuthContext, req: ApprovalRequest) -> None:
    """F-20: propagate a generic REJECTED / CANCELLED / EXPIRED outcome to the governed record."""
    if req.target_kind == "CAPACITY_PLAN":
        from app.academics.planning_service import sync_capacity_plan_with_request

        session.flush()
        sync_capacity_plan_with_request(session, context, req)


@guarded("approval.request.decide")
def decide_approval_request(
    session: Session,
    context: AuthContext,
    *,
    request_id: int,
    decision: str,
    remarks: str | None = None,
) -> ApprovalRequest:
    """Approve or reject a PENDING approval request with separation of duties."""
    context = _tenant_user(context)
    if decision not in (APPROVED, REJECTED):
        raise InvalidInput("decision must be APPROVED or REJECTED.")
    clean_remarks = None if remarks is None else text_value(remarks, "remarks", 500)

    expired_conflict = False
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=False)
        req = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == context.organization_id,
                ApprovalRequest.id == request_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        access = resolve(session, context)
        if org is None or not (access.tenant or access.schools):
            raise AccessDenied("Not permitted.")
        if req is None or not _in_context_scope(req, context):
            raise NotFound("Approval request not found.")
        _require_active(org)
        if req.requested_by_user_id == context.actor_user_id:
            raise AccessDenied(
                "Requester cannot approve or reject their own request.",
                reason="SELF_APPROVAL_FORBIDDEN",
            )
        delegation_id: int | None = None
        if not access.independent_allows(req.required_permission, req.school_id):
            delegation_id = delegated_authority(session, context, req)
            if delegation_id is None:
                access.independent_require(req.required_permission, req.school_id)
        if req.status != PENDING:
            raise Conflict(f"Approval request is already {req.status}.")

        now = session.scalar(select(UTC_NOW))
        if req.expires_at is not None and req.expires_at <= now:
            _expire(session, context, req)
            expired_conflict = True
        else:
            if delegation_id is not None and not rule_still_governs(session, req, lock=True):
                raise Conflict("Governing approval policy changed; delegated approval is no longer valid.")
            req.status = decision
            req.decided_at = now
            req.decided_by_user_id = context.actor_user_id
            req.decision_remarks = clean_remarks
            session.add(
                ApprovalDecision(
                    organization_id=req.organization_id,
                    approval_request_id=req.id,
                    actor_user_id=context.actor_user_id,
                    decision=decision,
                    remarks=clean_remarks,
                    delegation_id=delegation_id,
                )
            )
            tenant_event(
                session,
                context,
                f"approval_request.{decision.lower()}",
                req,
                changes={"status": decision, "remarks": clean_remarks, "delegation_id": delegation_id},
            )
            security_change(
                session,
                context,
                req.organization_id,
                "APPROVAL",
                f"approval_request.{decision.lower()}",
                reason=decision,
                school_id=req.school_id,
            )
            if decision == REJECTED:
                _sync_target(session, context, req)
    if expired_conflict:
        raise Conflict("Approval request has expired.")
    return req


@guarded("approval.request.cancel")
def cancel_approval_request(
    session: Session,
    context: AuthContext,
    *,
    request_id: int,
    remarks: str | None = None,
) -> ApprovalRequest:
    """Cancel a PENDING approval request (by requester or authorized approver)."""
    context = _tenant_user(context)
    clean_remarks = None if remarks is None else text_value(remarks, "remarks", 500)

    expired_conflict = False
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=False)
        req = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == context.organization_id,
                ApprovalRequest.id == request_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        access = resolve(session, context)
        if org is None or not (access.tenant or access.schools):
            raise AccessDenied("Not permitted.")
        if req is None or not _in_context_scope(req, context):
            raise NotFound("Approval request not found.")
        _require_active(org)
        if req.requested_by_user_id != context.actor_user_id:
            access.require(req.required_permission, req.school_id)
        if req.status != PENDING:
            raise Conflict(f"Approval request is already {req.status}.")
        now = session.scalar(select(UTC_NOW))
        if req.expires_at is not None and req.expires_at <= now:
            _expire(session, context, req)
            expired_conflict = True
        else:
            req.status = CANCELLED
            session.add(
                ApprovalDecision(
                    organization_id=req.organization_id,
                    approval_request_id=req.id,
                    actor_user_id=context.actor_user_id,
                    decision=CANCELLED,
                    remarks=clean_remarks,
                )
            )
            tenant_event(
                session,
                context,
                "approval_request.cancelled",
                req,
                changes={"status": CANCELLED, "remarks": clean_remarks},
            )
            _sync_target(session, context, req)
    if expired_conflict:
        raise Conflict("Approval request has expired.")
    return req


@guarded("approval.request.execute")
def mark_approval_executed(
    session: Session,
    context: AuthContext,
    *,
    request_id: int,
) -> ApprovalRequest:
    """Mark an APPROVED, unexpired request as executed exactly once.

    A rejected, cancelled, expired or pending request, an already executed one, and one
    whose approval has lapsed (``expires_at``) can never be executed. The consuming module
    calls this in the same step that performs the approved action.
    """
    context = _tenant_user(context)
    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=False)
        req = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.organization_id == context.organization_id,
                ApprovalRequest.id == request_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        access = resolve(session, context)
        if org is None or not (access.tenant or access.schools):
            raise AccessDenied("Not permitted.")
        if req is None or not _in_context_scope(req, context):
            raise NotFound("Approval request not found.")
        _require_active(org)
        if req.requested_by_user_id != context.actor_user_id:
            access.require(req.required_permission, req.school_id)
        if req.status != APPROVED:
            raise Conflict(f"Only APPROVED requests can be executed (current: {req.status}).")
        if req.executed_at is not None:
            raise Conflict("Approval request has already been executed.")
        now = session.scalar(select(UTC_NOW))
        if req.expires_at is not None and req.expires_at <= now:
            raise Conflict("The approval has expired and can no longer be executed.")
        req.executed_at = now
        req.executed_by_user_id = context.actor_user_id
        session.add(
            ApprovalDecision(
                organization_id=req.organization_id,
                approval_request_id=req.id,
                actor_user_id=context.actor_user_id,
                decision=EXECUTED,
                remarks=None,
            )
        )
        tenant_event(session, context, "approval_request.executed", req, changes={"executed": True})
        return req


def effective_status(req: ApprovalRequest, now: datetime) -> str:
    """What the request is *now*: a PENDING request past its deadline is EXPIRED."""
    if req.status == PENDING and req.expires_at is not None and req.expires_at <= now:
        return EXPIRED
    return req.status


def _in_context_scope(req: ApprovalRequest, context: AuthContext) -> bool:
    if context.scope is ScopeType.SCHOOL:
        return req.school_id in context.school_ids
    if context.tenant_only:
        return req.school_id is None
    return True


def _visible_to(access, context: AuthContext, delegated_ids: list[int]):
    """SQL for "the caller may see this": their own requests (in active context), or ones they may approve."""
    if context.scope is ScopeType.SCHOOL:
        own_cond = and_(
            ApprovalRequest.requested_by_user_id == context.actor_user_id,
            ApprovalRequest.school_id.in_(context.school_ids),
        )
    elif context.tenant_only:
        own_cond = and_(
            ApprovalRequest.requested_by_user_id == context.actor_user_id,
            ApprovalRequest.school_id.is_(None),
        )
    else:
        own_cond = ApprovalRequest.requested_by_user_id == context.actor_user_id
    conditions = [own_cond]
    if delegated_ids:
        conditions.append(ApprovalRequest.id.in_(delegated_ids))
    if access.tenant:
        conditions.append(ApprovalRequest.required_permission.in_(sorted(access.tenant)))
    for school, held in access.schools.items():
        if held:
            conditions.append(
                and_(
                    ApprovalRequest.school_id == school,
                    ApprovalRequest.required_permission.in_(sorted(held)),
                )
            )
    return or_(*conditions)


def list_approval_requests(
    session: Session,
    context: AuthContext,
    *,
    status: str | None = None,
    school_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[ApprovalRequest], int]:
    """List approval requests visible to ``context`` (Operations Inbox).

    Visibility, the status filter, ordering, paging and the total are all computed in SQL,
    so the total never counts a request the caller may not see. A PENDING request past its
    deadline is reported (and filtered) as EXPIRED; each row carries ``effective_status``.
    """
    context = _tenant_user(context)
    if status is not None and status not in APPROVAL_STATUSES:
        raise InvalidInput(f"status must be one of {sorted(APPROVAL_STATUSES)}.")
    if not isinstance(limit, int) or not isinstance(offset, int) or limit < 1 or offset < 0:
        raise InvalidInput("limit must be at least 1 and offset at least 0.")
    access = resolve(session, context)
    if not (access.tenant or access.schools):
        raise AccessDenied("Not permitted.")

    now = session.scalar(select(UTC_NOW))
    overdue = and_(
        ApprovalRequest.status == PENDING,
        ApprovalRequest.expires_at.is_not(None),
        ApprovalRequest.expires_at <= now,
    )
    where = [
        ApprovalRequest.organization_id == context.organization_id,
        _visible_to(access, context, _delegated_request_ids(session, context, now)),
    ]
    if status == PENDING:
        where.append(ApprovalRequest.status == PENDING)
        where.append(~overdue)
    elif status == EXPIRED:
        where.append(or_(ApprovalRequest.status == EXPIRED, overdue))
    elif status is not None:
        where.append(ApprovalRequest.status == status)
    if school_id is not None:
        where.append(ApprovalRequest.school_id == school_id)

    total = session.scalar(select(func.count(ApprovalRequest.id)).where(*where)) or 0
    rows = list(
        session.scalars(
            select(ApprovalRequest)
            .where(*where)
            .order_by(ApprovalRequest.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    active = _organization_active(session, context.organization_id)
    for row in rows:
        row.effective_status = effective_status(row, now)
        row.may_decide = _may_decide(session, context, access, row, now, active)
    return rows, total


def get_approval_request(
    session: Session,
    context: AuthContext,
    *,
    request_id: int,
    school_id: int | None = None,
) -> tuple[ApprovalRequest, list[ApprovalDecision]]:
    """Return one approval request and its decision history if authorized."""
    context = _tenant_user(context)
    access = resolve(session, context)
    if not (access.tenant or access.schools):
        raise AccessDenied("Not permitted.")
    query = select(ApprovalRequest).where(
        ApprovalRequest.organization_id == context.organization_id,
        ApprovalRequest.id == request_id,
    )
    if school_id is not None:
        query = query.where(ApprovalRequest.school_id == school_id)
    req = session.scalar(query)
    if req is None or not _in_context_scope(req, context):
        raise NotFound("Approval request not found.")
    if (
        req.requested_by_user_id != context.actor_user_id
        and not access.allows(req.required_permission, req.school_id)
        and not _covered_by_delegation(session, context, req)
    ):
        raise AccessDenied("Not permitted.")
    now = session.scalar(select(UTC_NOW))
    req.effective_status = effective_status(req, now)
    req.may_decide = _may_decide(
        session, context, access, req, now, _organization_active(session, req.organization_id)
    )
    if req.target_kind == "CAPACITY_PLAN":
        from app.academics.planning_service import capacity_plan_decision

        req.capacity_plan = capacity_plan_decision(session, context, req)
    history = list(
        session.scalars(
            select(ApprovalDecision)
            .where(
                ApprovalDecision.organization_id == req.organization_id,
                ApprovalDecision.approval_request_id == req.id,
            )
            .order_by(ApprovalDecision.id.asc())
        ).all()
    )
    return req, history


def _enforce_approval_rule_context(
    context: AuthContext, scope: ScopeType, school_id: int | None
) -> None:
    if scope is ScopeType.TENANT:
        if school_id is not None:
            raise InvalidInput("TENANT scope must not specify school_id.")
        if context.scope is ScopeType.SCHOOL:
            raise AccessDenied("School workspace cannot manage Trust-level approval policy rules.")
    else:
        if school_id is None:
            raise InvalidInput("SCHOOL scope requires school_id.")
        if context.scope is ScopeType.SCHOOL and school_id not in context.school_ids:
            raise AccessDenied("Workspace context does not match target school.")


def _rule_overlaps(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    if a_to is not None and a_to <= b_from:
        return False
    if b_to is not None and b_to <= a_from:
        return False
    return True


def _refuse_mandatory_override(
    session: Session,
    organization_id: int,
    *,
    scope: str,
    rule_code: str,
    effective_from: date,
    effective_to: date | None,
    lock: bool = False,
    target_kind: str | None = None,
    action_code: str | None = None,
) -> None:
    """A School may not write a rule where a mandatory Trust rule governs the same request type.

    This is early feedback. The guarantee itself is ``resolve_governing_rule``: if a mandatory rule
    is activated after (or concurrently with) a School rule, the mandatory rule still governs and
    the School rule stays inert, so the School cannot bypass it by winning a race.
    """
    if scope != ScopeType.SCHOOL.value:
        return
    # Most request types are identified by their rule code, so different codes are different
    # workflows. A workflow resolved by target and action alone (the pinned ones, such as capacity
    # plan approval) is one workflow whatever a rule is called, so a mandatory Trust rule for it
    # blocks a School rule of any code.
    by_workflow = (target_kind or "", action_code or "") in PINNED_APPROVE_PERMISSIONS
    same_workflow = (
        and_(ApprovalPolicyRule.target_kind == target_kind, ApprovalPolicyRule.action_code == action_code)
        if by_workflow
        else None
    )
    stmt = select(ApprovalPolicyRule).where(
        ApprovalPolicyRule.organization_id == organization_id,
        ApprovalPolicyRule.scope_type == ScopeType.TENANT.value,
        ApprovalPolicyRule.rule_code == rule_code if same_workflow is None else or_(ApprovalPolicyRule.rule_code == rule_code, same_workflow),
        ApprovalPolicyRule.is_mandatory.is_(True),
        ApprovalPolicyRule.status == "ACTIVE",
    )
    for mandatory in session.scalars(stmt.with_for_update() if lock else stmt).all():
        if _rule_overlaps(mandatory.effective_from, mandatory.effective_to, effective_from, effective_to):
            raise Conflict(
                "A mandatory Trust-level approval rule governs this request type for that period; "
                "a School cannot override, weaken or disable it."
            )


def list_approval_policy_rules(
    session: Session,
    context: AuthContext,
    *,
    scope: ScopeType | None = None,
    school_id: int | None = None,
    status: str | None = None,
) -> list[ApprovalPolicyRule]:
    context = _tenant_user(context)
    access = resolve(session, context)
    target_school = next(iter(context.school_ids), None) if context.scope is ScopeType.SCHOOL else school_id
    access.require("policy.view", target_school)
    if context.scope is ScopeType.SCHOOL and school_id is not None and school_id not in context.school_ids:
        raise AccessDenied("Workspace context does not match target school.")

    stmt = select(ApprovalPolicyRule).where(
        ApprovalPolicyRule.organization_id == context.organization_id
    )
    if context.scope is ScopeType.SCHOOL:
        stmt = stmt.where(
            or_(
                ApprovalPolicyRule.scope_type == ScopeType.TENANT.value,
                and_(
                    ApprovalPolicyRule.scope_type == ScopeType.SCHOOL.value,
                    ApprovalPolicyRule.school_id == target_school,
                ),
            )
        )
    else:
        if scope is not None:
            stmt = stmt.where(ApprovalPolicyRule.scope_type == scope.value)
        if school_id is not None:
            stmt = stmt.where(ApprovalPolicyRule.school_id == school_id)
    if status is not None:
        stmt = stmt.where(ApprovalPolicyRule.status == status.strip().upper())
    return list(session.scalars(stmt.order_by(ApprovalPolicyRule.rule_code, ApprovalPolicyRule.id.desc())).all())


def explain_approval_rule(
    session: Session,
    context: AuthContext,
    *,
    rule_code: str,
    target_kind: str,
    action_code: str,
    school_id: int | None = None,
    as_of: date | None = None,
    metrics: dict[str, int] | None = None,
) -> RuleResolution:
    """Read-only preview of which configured rule would govern a request, and what it displaces."""
    context = _tenant_user(context)
    scope = ScopeType.SCHOOL if school_id is not None else ScopeType.TENANT
    if context.scope is ScopeType.SCHOOL:
        if school_id is None:
            school_id = next(iter(context.school_ids), None)
            scope = ScopeType.SCHOOL
        elif school_id not in context.school_ids:
            raise AccessDenied("Workspace context does not match target school.")
    clean_code = text_value(rule_code, "rule_code", 64)
    clean_kind = canonical_discriminator(target_kind, "target_kind")
    clean_action = canonical_discriminator(action_code, "action_code")
    access = resolve(session, context)
    access.require("policy.view", school_id)
    if school_id is not None:
        school = session.scalar(
            select(School).where(School.organization_id == context.organization_id, School.id == school_id)
        )
        if school is None:
            raise NotFound("School not found.")
    return resolve_governing_rule(
        session,
        context.organization_id,
        rule_code=None if clean_code == "*" else clean_code,
        target_kind=clean_kind,
        action_code=clean_action,
        scope=scope,
        school_id=school_id,
        as_of=as_of,
        metrics=metrics,
    )


def create_approval_policy_rule(
    session: Session,
    context: AuthContext,
    *,
    scope: ScopeType,
    school_id: int | None,
    rule_code: str,
    target_kind: str,
    action_code: str,
    create_permission: str,
    approve_permission: str,
    required_steps: int = 1,
    allow_delegation: bool = False,
    threshold_json: dict[str, Any] | None = None,
    validity_hours: int = 72,
    effective_from: date,
    effective_to: date | None = None,
    change_reason: str,
    is_mandatory: bool = False,
) -> ApprovalPolicyRule:
    context = _tenant_user(context)
    _enforce_approval_rule_context(context, scope, school_id)
    if not isinstance(is_mandatory, bool):
        raise InvalidInput("is_mandatory must be true or false.")
    if is_mandatory and scope is not ScopeType.TENANT:
        raise InvalidInput("Only a Trust-level (TENANT) approval rule can be designated mandatory.")
    clean_rule_code = text_value(rule_code, "rule_code", 64)
    # NR-03: one canonical (upper-case) spelling, so the pinned-permission check below and every
    # database match agree regardless of how the caller cased the input.
    clean_kind = canonical_discriminator(target_kind, "target_kind")
    clean_action = canonical_discriminator(action_code, "action_code")
    clean_create_perm = text_value(create_permission, "create_permission", 64)
    clean_approve_perm = text_value(approve_permission, "approve_permission", 64)
    clean_reason = text_value(change_reason, "change_reason", 500)
    if clean_create_perm not in PERMISSIONS or clean_approve_perm not in PERMISSIONS:
        raise InvalidInput("create_permission and approve_permission must be valid institutional permissions.")
    if clean_approve_perm in RESERVED_GOVERNANCE:
        raise AccessDenied("Reserved governance permissions cannot be configured via custom approval rules.")
    pinned = PINNED_APPROVE_PERMISSIONS.get((clean_kind, clean_action))
    if pinned is not None and clean_approve_perm != pinned:
        raise AccessDenied(f"{clean_kind} {clean_action} rules must require {pinned}.")
    if required_steps != 1:
        raise InvalidInput("Multi-step approval workflows (required_steps > 1) are not supported in this release.")
    threshold_json = validate_threshold_spec(
        threshold_json, target_kind=clean_kind, action_code=clean_action
    )
    if validity_hours < 1 or validity_hours > 720:
        raise InvalidInput("validity_hours must be between 1 and 720.")
    if effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be after effective_from.")

    with service_transaction(session):
        org = lock_organization(session, context.organization_id, exclusive=False)
        access = resolve(session, context)
        if org is None:
            raise AccessDenied("Not permitted.")
        _require_active(org)
        access.require("approval_policy.manage", school_id)
        if school_id is not None:
            school = session.scalar(
                select(School).where(School.organization_id == org.id, School.id == school_id)
            )
            if school is None:
                raise NotFound("School not found.")
            if school.status != ACTIVE:
                raise Conflict("The school is not active.")
        _refuse_mandatory_override(
            session,
            org.id,
            scope=scope.value,
            rule_code=clean_rule_code,
            effective_from=effective_from,
            effective_to=effective_to,
            target_kind=clean_kind,
            action_code=clean_action,
        )

        row = ApprovalPolicyRule(
            organization_id=org.id,
            scope_type=scope.value,
            school_id=school_id,
            rule_code=clean_rule_code,
            target_kind=clean_kind,
            action_code=clean_action,
            create_permission=clean_create_perm,
            approve_permission=clean_approve_perm,
            required_steps=required_steps,
            allow_delegation=allow_delegation,
            threshold_json=threshold_json,
            validity_hours=validity_hours,
            effective_from=effective_from,
            effective_to=effective_to,
            status="DRAFT",
            change_reason=clean_reason,
            created_by_user_id=context.actor_user_id,
            is_mandatory=is_mandatory,
        )
        session.add(row)
        session.flush()
        tenant_event(
            session,
            context,
            "approval_policy_rule.created",
            row,
            changes={
                "rule_code": clean_rule_code,
                "scope_type": row.scope_type,
                "school_id": school_id,
                "is_mandatory": is_mandatory,
            },
        )
        return row


def activate_approval_policy_rule(
    session: Session,
    context: AuthContext,
    *,
    rule_id: int,
    expected_row_version: int,
) -> ApprovalPolicyRule:
    context = _tenant_user(context)
    with service_transaction(session):
        # Serialize activations of one scope (as the policies service does): Trust-scope writers take the
        # organization exclusively, School-scope writers the School row, so two overlapping activations
        # (or a mandatory rule and a School override) cannot both pass the overlap checks.
        scope_row = session.execute(
            select(ApprovalPolicyRule.scope_type, ApprovalPolicyRule.school_id).where(
                ApprovalPolicyRule.organization_id == context.organization_id,
                ApprovalPolicyRule.id == rule_id,
            )
        ).first()
        if scope_row is None:
            lock_organization(session, context.organization_id, exclusive=False)  # F-49: before any read
        elif scope_row.school_id is None:
            lock_organization(session, context.organization_id, exclusive=True)
        else:
            lock_organization(session, context.organization_id, exclusive=False)
            session.scalar(
                select(School.id)
                .where(School.organization_id == context.organization_id, School.id == scope_row.school_id)
                .with_for_update()
            )
        row = session.scalar(
            select(ApprovalPolicyRule)
            .where(
                ApprovalPolicyRule.organization_id == context.organization_id,
                ApprovalPolicyRule.id == rule_id,
            )
            .with_for_update()
        )
        if row is None:
            raise NotFound("Approval policy rule not found.")
        if scope_row is not None and (row.scope_type, row.school_id) != (scope_row.scope_type, scope_row.school_id):
            raise Conflict("Approval policy rule was modified concurrently.")
        _enforce_approval_rule_context(context, ScopeType(row.scope_type), row.school_id)
        access = resolve(session, context)
        access.require("approval_policy.manage", row.school_id)
        if row.school_id is not None:
            school = session.scalar(
                select(School).where(School.organization_id == context.organization_id, School.id == row.school_id)
            )
            if school is None or school.status != ACTIVE:
                raise Conflict("The school is not active.")
        if row.row_version != expected_row_version:
            raise Conflict("Approval policy rule was modified concurrently.")
        if row.status != "DRAFT":
            raise Conflict("Only DRAFT approval policy rules can be activated.")
        pinned = PINNED_APPROVE_PERMISSIONS.get((row.target_kind.upper(), row.action_code.upper()))
        if pinned is not None and row.approve_permission != pinned:
            raise AccessDenied(f"{row.target_kind} {row.action_code} rules must require {pinned}.")
        if row.required_steps != 1:
            raise InvalidInput("Unsupported multi-step approval policy configuration cannot be activated.")
        if row.threshold_json is not None:
            validate_threshold_spec(
                row.threshold_json, target_kind=row.target_kind, action_code=row.action_code
            )

        peers = session.scalars(
            select(ApprovalPolicyRule)
            .where(
                ApprovalPolicyRule.organization_id == context.organization_id,
                ApprovalPolicyRule.scope_type == row.scope_type,
                ApprovalPolicyRule.school_id == row.school_id,
                ApprovalPolicyRule.target_kind == row.target_kind,
                ApprovalPolicyRule.action_code == row.action_code,
                ApprovalPolicyRule.status == "ACTIVE",
                ApprovalPolicyRule.id != row.id,
            )
            .with_for_update()
        ).all()
        for peer in peers:
            if not _rule_overlaps(peer.effective_from, peer.effective_to, row.effective_from, row.effective_to):
                continue
            if peer.rule_code == row.rule_code:
                raise Conflict("An active approval policy rule already covers an overlapping period at this scope.")
            if row.threshold_json is not None and peer.threshold_json is not None:
                if _thresholds_overlap(row.threshold_json, peer.threshold_json):
                    raise Conflict(
                        "An active threshold approval rule already covers an overlapping value range at this scope."
                    )
        _refuse_mandatory_override(
            session,
            context.organization_id,
            scope=row.scope_type,
            rule_code=row.rule_code,
            effective_from=row.effective_from,
            effective_to=row.effective_to,
            lock=True,
            target_kind=row.target_kind,
            action_code=row.action_code,
        )
        # A mandatory Trust rule displaces overlapping School rules without deleting or rewriting
        # them: they stay as recorded and are simply never chosen while it is in force.
        displaced: list[int] = []
        if row.is_mandatory:
            school_rules = session.scalars(
                select(ApprovalPolicyRule)
                .where(
                    ApprovalPolicyRule.organization_id == context.organization_id,
                    ApprovalPolicyRule.scope_type == ScopeType.SCHOOL.value,
                    ApprovalPolicyRule.rule_code == row.rule_code,
                    ApprovalPolicyRule.status == "ACTIVE",
                )
                .with_for_update()
            ).all()
            displaced = sorted(
                r.id
                for r in school_rules
                if _rule_overlaps(r.effective_from, r.effective_to, row.effective_from, row.effective_to)
            )

        row.status = "ACTIVE"
        row.row_version += 1
        session.flush()
        tenant_event(
            session,
            context,
            "approval_policy_rule.activated",
            row,
            changes={"rule_code": row.rule_code, "is_mandatory": row.is_mandatory, "displaced_school_rule_ids": displaced},
        )
        return row


def retire_approval_policy_rule(
    session: Session,
    context: AuthContext,
    *,
    rule_id: int,
    expected_row_version: int,
    change_reason: str,
) -> ApprovalPolicyRule:
    context = _tenant_user(context)
    clean_reason = text_value(change_reason, "change_reason", 500)
    with service_transaction(session):
        lock_organization(session, context.organization_id, exclusive=False)  # F-49: before any read
        row = session.scalar(
            select(ApprovalPolicyRule)
            .where(
                ApprovalPolicyRule.organization_id == context.organization_id,
                ApprovalPolicyRule.id == rule_id,
            )
            .with_for_update()
        )
        if row is None:
            raise NotFound("Approval policy rule not found.")
        _enforce_approval_rule_context(context, ScopeType(row.scope_type), row.school_id)
        access = resolve(session, context)
        access.require("approval_policy.manage", row.school_id)
        if row.school_id is not None:
            school = session.scalar(
                select(School).where(School.organization_id == context.organization_id, School.id == row.school_id)
            )
            if school is None or school.status != ACTIVE:
                raise Conflict("The school is not active.")
        if row.row_version != expected_row_version:
            raise Conflict("Approval policy rule was modified concurrently.")
        if row.status == "RETIRED":
            raise Conflict("Approval policy rule is already retired.")

        row.status = "RETIRED"
        row.change_reason = clean_reason
        row.row_version += 1
        session.flush()
        tenant_event(
            session,
            context,
            "approval_policy_rule.retired",
            row,
            changes={"rule_code": row.rule_code, "is_mandatory": row.is_mandatory},
        )
        return row
