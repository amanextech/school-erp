"""Focused unit tests for SCHOOL-FOUNDATION-002 (no persistent or disposable DB required)."""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from app.api.schemas import CampusOut, SchoolUpdateIn
from app.authz.access import Access
from app.authz.context import AuthContext, ScopeType
from app.authz.permissions import CATALOGUE, SCHOOL_APPLICABLE
from app.errors import AccessDenied, Conflict
from app.organizations import members as member_service
from app.organizations import roles as role_service
from app.organizations import schools as school_service


def test_permission_catalogue_school_boundaries() -> None:
    for school_perm in (
        "membership.invite_school",
        "campus.manage",
        "campus_assignment.manage",
        "role.manage",
        "membership.manage",
        "school.administer",
    ):
        assert school_perm in CATALOGUE
        assert school_perm in SCHOOL_APPLICABLE
    for trust_only in (
        "organization.manage",
        "school.create",
        "school_principal.manage",
        "campus.manage_shared",
        "support_grant.view",
        "support_grant.authorize",
        "privacy_request.view",
        "privacy_request.manage",
    ):
        assert trust_only in CATALOGUE
        assert trust_only not in SCHOOL_APPLICABLE


def test_school_update_schema_validation() -> None:
    valid = SchoolUpdateIn(
        expected_row_version=1,
        display_name="QA School Updated",
        contact_email="school@example.com",
    )
    assert valid.display_name == "QA School Updated"
    assert valid.school_code is None
    assert valid.status is None

    with pytest.raises(ValidationError):
        SchoolUpdateIn(expected_row_version=0, display_name="X")

    with pytest.raises(ValidationError):
        SchoolUpdateIn(expected_row_version=1, unknown_field="nope")  # type: ignore[call-arg]


def test_campus_out_schema() -> None:
    out = CampusOut(
        id=1,
        organization_id=1,
        campus_code="MAIN",
        name="Main Campus",
        address_json={"city": "Bengaluru"},
        status="ACTIVE",
        created_at="2026-12-12T00:00:00Z",  # type: ignore[arg-type]
        updated_at="2026-12-12T00:00:00Z",  # type: ignore[arg-type]
        row_version=1,
    )
    assert out.name == "Main Campus"
    assert out.campus_code == "MAIN"


def test_list_campuses_denies_without_school_campus_view() -> None:
    session = MagicMock()
    session.begin.return_value.__enter__ = MagicMock(return_value=None)
    session.begin.return_value.__exit__ = MagicMock(return_value=False)
    ctx = AuthContext(actor_user_id=5, organization_id=1, scope=ScopeType.TENANT)
    access = Access(tenant=frozenset(), schools={1: frozenset({"school.view"})})

    with (
        patch.object(school_service, "_context", return_value=ctx),
        patch.object(school_service.repository, "_access", return_value=access),
    ):
        with pytest.raises(AccessDenied):
            school_service.list_school_campuses_for_user(session, 5, 1, 2)


def test_list_members_denies_principal_for_other_school_or_tenant_wide() -> None:
    session = MagicMock()
    session.begin.return_value.__enter__ = MagicMock(return_value=None)
    session.begin.return_value.__exit__ = MagicMock(return_value=False)
    ctx = AuthContext(actor_user_id=5, organization_id=1, scope=ScopeType.TENANT)
    access = Access(tenant=frozenset(), schools={1: frozenset({"membership.view"})})

    with (
        patch.object(member_service, "_require_tenant_user", return_value=ctx),
        patch.object(member_service, "resolve", return_value=access),
        patch.object(member_service, "record_refusal"),
    ):
        with pytest.raises(AccessDenied):
            member_service.list_members_for_user(session, 5, 1, school_id=None)
        with pytest.raises(AccessDenied):
            member_service.list_members_for_user(session, 5, 1, school_id=2)


def test_list_roles_and_assignments_deny_other_school() -> None:
    session = MagicMock()
    session.begin.return_value.__enter__ = MagicMock(return_value=None)
    session.begin.return_value.__exit__ = MagicMock(return_value=False)
    ctx = AuthContext(actor_user_id=5, organization_id=1, scope=ScopeType.TENANT)
    access = Access(tenant=frozenset(), schools={1: frozenset({"role.view"})})

    with (
        patch.object(role_service, "_require_tenant_user", return_value=ctx),
        patch.object(role_service, "resolve", return_value=access),
        patch.object(role_service, "record_refusal"),
    ):
        with pytest.raises(AccessDenied):
            role_service.list_roles_for_user(session, 5, 1, school_id=2)
        with pytest.raises(AccessDenied):
            role_service.list_role_assignments_for_user(session, 5, 1, school_id=2)


def test_invite_member_rejects_trust_wide_role_at_school_scope() -> None:
    session = MagicMock()
    session.begin.return_value.__enter__ = MagicMock(return_value=None)
    session.begin.return_value.__exit__ = MagicMock(return_value=False)
    ctx = AuthContext(actor_user_id=5, organization_id=1, scope=ScopeType.TENANT)
    access = Access(
        tenant=frozenset(),
        schools={1: frozenset({"membership.invite_school", "role.assign"})},
    )
    role = MagicMock(is_system_role=False)

    with (
        patch.object(member_service, "_require_tenant_user", return_value=ctx),
        patch.object(member_service, "resolve", return_value=access),
    ):
        session.scalar.side_effect = [role, "2026-12-12T00:00:00Z", None, None]
        session.scalars.return_value = ["organization.manage", "school.view"]
        with pytest.raises(Conflict, match="organization-wide permissions"):
            member_service.invite_member_for_user(
                session,
                actor_user_id=5,
                organization_id=1,
                invited_email="teacher@example.com",
                role_id=9,
                scope_type=ScopeType.SCHOOL,
                school_id=1,
                expires_at=datetime(2026, 12, 20, tzinfo=UTC),
            )


def test_migration_0022_metadata() -> None:
    path = Path("migrations/versions/0022_school_invitation_permission.py")
    spec = importlib.util.spec_from_file_location("m0022", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.revision == "0022"
    assert mod.down_revision == "0021"
