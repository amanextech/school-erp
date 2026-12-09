import pytest
from org_support import Sessions, make_tenant, run, tenant_context

from app.organizations import repository, service
from app.errors import AccessDenied, Conflict, InvalidInput

pytestmark = pytest.mark.integration


def _create(sessions: Sessions, context, **values):
    return run(sessions, service.create_campus, context, **({"name": "Site"} | values))


def test_campus_code_is_optional_and_unique_within_an_organization(sessions: Sessions) -> None:
    first, second = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    assert first.campuses[0].campus_code == second.campuses[0].campus_code == "C1"
    with pytest.raises(Conflict):
        _create(sessions, first.context, campus_code="c1")
    # Several campuses may have no code; blank is stored as no code.
    assert _create(sessions, first.context).campus_code is None
    assert _create(sessions, first.context, campus_code="  ").campus_code is None


def test_address_round_trips_as_structured_data(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    address = {"line1": "12 Synthetic Road", "city": "અમદાવાદ", "pin": "000000"}
    created = _create(sessions, tenant.context, address=address)
    stored = run(sessions, repository.get_campus, tenant.context, created.id)
    assert stored.address_json == address
    cleared = run(
        sessions,
        service.update_campus,
        tenant.context,
        created.id,
        expected_row_version=1,
        address=None,
    )
    assert cleared.address_json is None


def test_rename_and_lifecycle_keep_identity(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    campus = tenant.campuses[0]
    changed = run(
        sessions,
        service.update_campus,
        tenant.context,
        campus.id,
        expected_row_version=1,
        name="Renamed site",
        status="INACTIVE",
    )
    assert (changed.id, changed.name, changed.status, changed.campus_code) == (
        campus.id,
        "Renamed site",
        "INACTIVE",
        "C1",
    )


@pytest.mark.parametrize(
    "values",
    [{"name": " "}, {"name": "x" * 181}, {"campus_code": "x" * 41}, {"address": ["a"]}],
)
def test_invalid_input_is_rejected(sessions: Sessions, values: dict) -> None:
    tenant = make_tenant(sessions, "A")
    with pytest.raises(InvalidInput):
        _create(sessions, tenant.context, **values)


def test_campus_needs_an_existing_organization(sessions: Sessions) -> None:
    with pytest.raises(AccessDenied):
        _create(sessions, tenant_context(999_999, 1))
