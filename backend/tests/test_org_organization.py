import pytest
from org_support import (
    Sessions,
    appoint_admin,
    make_tenant,
    platform_of,
    run,
    school_context,
)

from app.organizations import repository, service
from app.errors import (
    AccessDenied,
    ConcurrentUpdate,
    Conflict,
    InvalidInput,
    NotFound,
)

pytestmark = pytest.mark.integration


def _create(sessions: Sessions, **overrides):
    values = {"legal_name": "Synthetic Trust", "display_name": "Trust", "timezone": "Asia/Kolkata"}
    return run(sessions, service.create_organization, platform_of(sessions), **(values | overrides))


def test_creation_sets_identity_and_metadata(sessions: Sessions) -> None:
    created = _create(sessions, display_name="  વિદ્યા ટ્રસ્ટ  ")
    assert created.id > 0
    assert created.status == "ACTIVE"
    assert created.row_version == 1
    assert created.created_at and created.updated_at
    context = appoint_admin(sessions, created.id).context
    stored = run(sessions, repository.get_organization, context)
    assert stored.display_name == "વિદ્યા ટ્રસ્ટ"


def test_names_are_not_identity(sessions: Sessions) -> None:
    first, second = _create(sessions), _create(sessions)
    assert first.id != second.id  # no approved uniqueness rule on organization names


def test_rename_keeps_identity_and_advances_version(sessions: Sessions) -> None:
    created = _create(sessions)
    renamed = run(
        sessions,
        service.update_organization,
        appoint_admin(sessions, created.id).context,
        expected_row_version=1,
        display_name="Renamed Trust",
    )
    assert (renamed.id, renamed.display_name, renamed.row_version) == (
        created.id,
        "Renamed Trust",
        2,
    )
    assert renamed.legal_name == "Synthetic Trust"
    assert renamed.updated_at > created.updated_at
    assert renamed.created_at == created.created_at


def test_stale_rename_is_refused(sessions: Sessions) -> None:
    context = appoint_admin(sessions, _create(sessions).id).context
    run(sessions, service.update_organization, context, expected_row_version=1, display_name="A")
    with pytest.raises(ConcurrentUpdate):
        run(
            sessions,
            service.update_organization,
            context,
            expected_row_version=1,
            display_name="B",
        )
    assert run(sessions, repository.get_organization, context).display_name == "A"


def test_suspension_stops_new_structure_and_can_be_reversed(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    organization_id = tenant.organization.id
    run(sessions, service.set_organization_status, platform_of(sessions), organization_id, "INACTIVE")
    with pytest.raises(Conflict):
        run(
            sessions,
            service.create_school,
            tenant.context,
            school_code="NEW",
            legal_name="New",
            display_name="New",
        )
    with pytest.raises(Conflict):
        run(sessions, service.create_campus, tenant.context, name="New site")
    assert len(run(sessions, repository.list_schools, tenant.context)) == 2  # still readable

    restored = run(sessions, service.set_organization_status, platform_of(sessions), organization_id, "ACTIVE")
    assert restored.status == "ACTIVE"
    run(sessions, service.create_campus, tenant.context, name="New site")


@pytest.mark.parametrize(
    "overrides",
    [
        {"legal_name": "   "},
        {"legal_name": "x" * 241},
        {"display_name": ""},
        {"display_name": None},
        {"timezone": "India"},
        {"timezone": "asia/kolkata"},
    ],
)
def test_invalid_input_is_rejected(sessions: Sessions, overrides: dict) -> None:
    with pytest.raises(InvalidInput):
        _create(sessions, **overrides)


def test_unknown_status_and_organization(sessions: Sessions) -> None:
    organization_id = _create(sessions).id
    with pytest.raises(InvalidInput):
        run(sessions, service.set_organization_status, platform_of(sessions), organization_id, "DELETED")
    with pytest.raises(NotFound):
        run(sessions, service.set_organization_status, platform_of(sessions), organization_id + 999, "ACTIVE")


def test_tenant_authority_cannot_provision(sessions: Sessions) -> None:
    organization_id = _create(sessions).id
    context = appoint_admin(sessions, organization_id).context
    with pytest.raises(AccessDenied):
        run(
            sessions,
            service.create_organization,
            context,
            legal_name="Another",
            display_name="Another",
            timezone="Asia/Kolkata",
        )
    with pytest.raises(AccessDenied):
        run(sessions, service.set_organization_status, context, organization_id, "INACTIVE")
    with pytest.raises(AccessDenied):
        run(
            sessions,
            service.update_organization,
            school_context(organization_id, context.actor_user_id, 1),
            expected_row_version=1,
            display_name="Nope",
        )
