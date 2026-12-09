"""What a school-level administrator may change, and what stays with the organization
(F2B-Q2). Permissions and scope decide; role names never do."""

import pytest
from audit_support import events
from org_support import Sessions, make_principal, make_tenant, run

from app.errors import AccessDenied, InvalidInput, NotFound
from app.organizations import repository, service

pytestmark = pytest.mark.integration

CONTACT = {
    "contact_email": "office@school.test",
    "contact_phone": "+91 (265) 555-0101",
    "contact_address": "1 Synthetic Road, Vadodara",
}


@pytest.fixture
def world(sessions: Sessions):
    tenant = make_tenant(sessions, "A")
    return tenant, make_principal(sessions, tenant, "anything", 0)


def _update(sessions: Sessions, context, school, version: int = 1, **changes):
    return run(
        sessions,
        service.update_school,
        context,
        school.id,
        expected_row_version=version,
        **changes,
    )


def test_names_and_contacts_of_their_own_school(sessions: Sessions, world) -> None:
    tenant, principal = world
    changed = _update(
        sessions,
        principal.context,
        tenant.schools[0],
        legal_name="New Legal Name",
        display_name="New Name",
        **CONTACT,
    )
    stored = run(sessions, repository.list_schools, principal.context)[0]
    assert (stored.display_name, stored.contact_email) == ("New Name", CONTACT["contact_email"])
    assert stored.contact_phone == CONTACT["contact_phone"]
    cleared = _update(
        sessions, principal.context, tenant.schools[0], changed.row_version, contact_phone=None
    )
    assert cleared.contact_phone is None
    recorded = events(sessions, action_code="school.updated")
    assert [e["actor_id"] for e in recorded] == [principal.user_id] * 2
    assert {e["school_id"] for e in recorded} == {tenant.schools[0].id}


def test_not_another_school(sessions: Sessions, world) -> None:
    tenant, principal = world
    with pytest.raises(NotFound):
        _update(sessions, principal.context, tenant.schools[1], **CONTACT)


@pytest.mark.parametrize(
    "change", [{"school_code": "NEW"}, {"status": "INACTIVE"}], ids=["code", "status"]
)
def test_code_and_status_stay_with_the_organization(
    sessions: Sessions, world, change: dict
) -> None:
    tenant, principal = world
    with pytest.raises(AccessDenied):
        _update(sessions, principal.context, tenant.schools[0], display_name="x", **change)
    assert events(sessions, action_code="school.updated") == []
    assert _update(sessions, tenant.context, tenant.schools[0], **change)


@pytest.mark.parametrize(
    "operation, arguments",
    [
        (service.create_school, {"school_code": "S9", "legal_name": "x", "display_name": "x"}),
        (service.create_campus, {"name": "x"}),
        (service.assign_campus, {"starts_on": "2026-04-01"}),
        (service.update_organization, {"expected_row_version": 1, "display_name": "x"}),
    ],
    ids=["create school", "create campus", "link school and campus", "organization details"],
)
def test_structure_stays_with_the_organization(
    sessions: Sessions, world, operation, arguments: dict
) -> None:
    from datetime import date

    tenant, principal = world
    if operation is service.assign_campus:
        arguments = {
            "school_id": tenant.schools[0].id,
            "campus_id": tenant.campuses[0].id,
            "starts_on": date(2026, 4, 1),
        }
    with pytest.raises(AccessDenied):
        run(sessions, operation, principal.context, **arguments)


def test_contacts_need_the_delegated_permission(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    # Named like a principal, but only able to look.
    viewer = make_principal(sessions, tenant, "principal", 0, permissions=["school.view"])
    with pytest.raises(AccessDenied):
        _update(sessions, viewer.context, tenant.schools[0], **CONTACT)


@pytest.mark.parametrize(
    "change",
    [
        {"contact_email": "not-an-address"},
        {"contact_phone": "call me"},
        {"contact_phone": "1" * 40},
        {"contact_address": "x" * 501},
    ],
    ids=["email", "phone words", "phone length", "address length"],
)
def test_contact_values_are_validated(sessions: Sessions, world, change: dict) -> None:
    tenant, principal = world
    with pytest.raises(InvalidInput):
        _update(sessions, principal.context, tenant.schools[0], **change)


def test_a_blank_contact_value_clears_it(sessions: Sessions, world) -> None:
    tenant, principal = world
    set_ = _update(sessions, principal.context, tenant.schools[0], **CONTACT)
    cleared = _update(
        sessions, principal.context, tenant.schools[0], set_.row_version, contact_address="   "
    )
    assert cleared.contact_address is None
