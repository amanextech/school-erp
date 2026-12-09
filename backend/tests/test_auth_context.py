import pytest

from app.authz.context import AuthContext, ScopeType


def test_there_is_no_default_context() -> None:
    with pytest.raises(TypeError):
        AuthContext()  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "overrides",
    [
        {"organization_id": 0},
        {"organization_id": None},
        {"actor_user_id": True},
        {"school_ids": frozenset()},  # SCHOOL scope with no school
        {"scope": ScopeType.TENANT},  # TENANT scope that also lists schools
        {"school_ids": frozenset({0})},
        {"scope": "TENANT", "school_ids": frozenset()},
    ],
)
def test_ambiguous_or_incomplete_contexts_are_rejected(overrides: dict) -> None:
    values = {
        "actor_user_id": 1,
        "organization_id": 10,
        "scope": ScopeType.SCHOOL,
        "school_ids": frozenset({100}),
    }
    with pytest.raises(ValueError):
        AuthContext(**(values | overrides))


def test_scope_never_crosses_organizations() -> None:
    school = AuthContext(
        actor_user_id=1, organization_id=10, scope=ScopeType.SCHOOL, school_ids=frozenset({100})
    )
    tenant = AuthContext(actor_user_id=1, organization_id=10, scope=ScopeType.TENANT)

    assert school.covers_school(10, 100)
    assert not school.covers_school(10, 101)
    assert not school.covers_school(11, 100)
    assert tenant.covers_school(10, 101)
    assert not tenant.covers_school(11, 101)
