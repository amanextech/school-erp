"""Server-controlled approval policy registry (TRUST-013 / FOUNDATION-FIX-001 F-02).

Who may *ask for* an approval and who may *grant* it is decided here, by the product, and
never by the requester. A request names only a registered ``request_type``; the permission
needed to approve it, the permission needed to ask, the allowed scopes and the lifetime all
come from the policy. There is no way for a client to supply or weaken them.

APPROVED POLICIES: none yet. The Product Owner has not approved any Trust-level approval
type, and Admissions, Student and Fee approval rules are explicitly not approved either, so
``APPROVED_POLICIES`` is empty and every request is refused as unavailable. This is deliberate:
an action with no approved policy cannot be approved by anyone.

EXTENSION CONTRACT. When a policy is approved, add one ``ApprovalPolicy`` to
``APPROVED_POLICIES`` in the release that implements the action, together with the code that
executes it. Permissions must exist in ``app.authz.permissions.CATALOGUE`` (a new permission
is a release and migration, not configuration); a SCHOOL scope needs permissions that can be
held for a school. ``register_policy`` enforces both at import time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from app.authz.context import ScopeType
from app.authz.permissions import CATALOGUE, SCHOOL_APPLICABLE
from app.errors import InvalidInput


@dataclass(frozen=True)
class ApprovalPolicy:
    request_type: str
    description: str
    target_kinds: frozenset[str]
    actions: frozenset[str]
    create_permission: str
    approve_permission: str
    scopes: frozenset[ScopeType]
    default_validity: timedelta = timedelta(days=7)
    max_validity: timedelta = timedelta(days=30)


# Approved Trust-level approval types. Intentionally empty (see module docstring).
APPROVED_POLICIES: tuple[ApprovalPolicy, ...] = ()

_REGISTRY: dict[str, ApprovalPolicy] = {}


def register_policy(policy: ApprovalPolicy) -> None:
    """Validate and register a policy; registering a different policy for a type is refused."""
    if not policy.request_type.strip() or not policy.scopes:
        raise ValueError("A policy needs a request type and at least one scope.")
    for permission in (policy.create_permission, policy.approve_permission):
        if permission not in CATALOGUE:
            raise ValueError(f"{permission!r} is not in the permission catalogue.")
    if ScopeType.SCHOOL in policy.scopes and not {
        policy.create_permission,
        policy.approve_permission,
    } <= SCHOOL_APPLICABLE:
        raise ValueError("A school-scoped policy needs permissions that can be held per school.")
    if not timedelta(0) < policy.default_validity <= policy.max_validity:
        raise ValueError("default_validity must be positive and no longer than max_validity.")
    existing = _REGISTRY.get(policy.request_type)
    if existing is not None and existing != policy:
        raise ValueError(f"{policy.request_type!r} is already registered with another policy.")
    _REGISTRY[policy.request_type] = policy


for _policy in APPROVED_POLICIES:
    register_policy(_policy)


def get_policy(request_type: str) -> ApprovalPolicy:
    policy = _REGISTRY.get(request_type)
    if policy is None:
        raise InvalidInput(
            "This action has no approved approval policy, so it cannot be requested."
        )
    return policy


def registered_policies() -> list[ApprovalPolicy]:
    return sorted(_REGISTRY.values(), key=lambda item: item.request_type)
