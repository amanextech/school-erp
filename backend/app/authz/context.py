"""Who is asking, and about which organization.

**A context grants nothing.** It identifies an actor and what they are asking about;
every operation reads the actor's membership, roles and grants from the database at
that moment (``app.authz.access``). Nothing is cached, so a revocation applies to the
next operation.

* ``actor_user_id`` must come from authentication (Milestone 1B), never from request
  data. Until then no application code builds a context and there are no routes.
* Organization and school IDs sent by a client may be used here: they can only
  select among what the actor already holds.
* There is no default, anonymous or all-tenant context.
* ``correlation_id`` ties together the audit records of one request. It is set when
  the context is built and identifies nobody.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum

from app.errors import AccessDenied


class ScopeType(Enum):
    """Release 1 grants are organization-wide or per school (004-F-01)."""

    TENANT = "TENANT"
    SCHOOL = "SCHOOL"


def _correlation_field():
    return field(default_factory=lambda: str(uuid.uuid4()), compare=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthContext:
    """A tenant user's request.

    ``SCHOOL`` scope narrows the request to ``school_ids``: it removes
    organization-wide actions and other schools, and never adds anything.
    """

    actor_user_id: int
    organization_id: int
    scope: ScopeType
    school_ids: frozenset[int] = frozenset()
    tenant_only: bool = False
    correlation_id: str = _correlation_field()

    def __post_init__(self) -> None:
        _require_ids(self, "actor_user_id", "organization_id")
        _require_uuid(self.correlation_id)
        if not isinstance(self.scope, ScopeType):
            raise ValueError("scope must be a ScopeType")
        if not isinstance(self.school_ids, frozenset) or not all(map(_is_id, self.school_ids)):
            raise ValueError("school_ids must be a frozenset of positive integers")
        # An empty school list never means "all schools".
        if (self.scope is ScopeType.SCHOOL) != bool(self.school_ids):
            raise ValueError("SCHOOL scope needs school_ids; TENANT scope takes none")

    def covers_school(self, organization_id: int, school_id: int) -> bool:
        """Whether the request includes this school. Not a permission check."""
        if organization_id != self.organization_id:
            return False
        return self.scope is ScopeType.TENANT or school_id in self.school_ids


@dataclass(frozen=True, slots=True, kw_only=True)
class PlatformContext:
    """A platform operator's request. Names no organization and reads no tenant data."""

    actor_user_id: int
    correlation_id: str = _correlation_field()

    def __post_init__(self) -> None:
        _require_ids(self, "actor_user_id")
        _require_uuid(self.correlation_id)


@dataclass(frozen=True, slots=True, kw_only=True)
class SupportContext:
    """A platform operator acting under one customer-authorized support grant."""

    actor_user_id: int
    organization_id: int
    grant_id: int
    correlation_id: str = _correlation_field()

    def __post_init__(self) -> None:
        _require_ids(self, "actor_user_id", "organization_id", "grant_id")
        _require_uuid(self.correlation_id)

    # A support grant is not a workspace. Services that decide by workspace are not
    # open to support, so asking one for these is a refusal rather than a crash.
    @property
    def scope(self) -> ScopeType:
        raise AccessDenied("Support access does not include this operation.")

    @property
    def school_ids(self) -> frozenset[int]:
        raise AccessDenied("Support access does not include this operation.")


def _require_ids(instance: object, *names: str) -> None:
    for name in names:
        if not _is_id(getattr(instance, name)):
            raise ValueError(f"{name} must be a positive integer")


def _require_uuid(value: object) -> None:
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError("correlation_id must be a canonical UUID string")


def _is_id(value: object) -> bool:
    return type(value) is int and value > 0
