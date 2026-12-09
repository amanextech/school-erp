from threading import Barrier, Thread

import pytest
from org_support import Sessions, make_tenant, run, tenant_context
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.organizations import repository, service
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput

pytestmark = pytest.mark.integration


def _create(sessions: Sessions, context, code: str):
    return run(
        sessions,
        service.create_school,
        context,
        school_code=code,
        legal_name="Synthetic School",
        display_name="School",
    )


def test_an_organization_has_several_schools(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    listed = run(sessions, repository.list_schools, tenant.context)
    assert [school.school_code for school in listed] == ["S1", "S2"]
    assert {school.organization_id for school in listed} == {tenant.organization.id}


def test_code_is_unique_within_an_organization_only(sessions: Sessions) -> None:
    first, second = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    # Both tenants already have S1 and S2.
    assert first.schools[0].school_code == second.schools[0].school_code
    for duplicate in ("S1", "s1", " S1 "):
        with pytest.raises(Conflict):
            _create(sessions, first.context, duplicate)
    assert len(run(sessions, repository.list_schools, first.context)) == 2


def test_school_needs_an_existing_organization(sessions: Sessions) -> None:
    missing = tenant_context(999_999, 1)
    with pytest.raises(AccessDenied):
        _create(sessions, missing, "X")
    with pytest.raises(IntegrityError):
        with sessions() as session, session.begin():
            session.execute(
                text(
                    "INSERT INTO school (organization_id, school_code, legal_name,"
                    " display_name, status, row_version)"
                    " VALUES (999999, 'X', 'x', 'x', 'ACTIVE', 1)"
                )
            )


def test_rename_recode_and_lifecycle_keep_identity(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    school = tenant.schools[0]
    changed = run(
        sessions,
        service.update_school,
        tenant.context,
        school.id,
        expected_row_version=1,
        school_code="NEW1",
        display_name="Renamed",
        status="INACTIVE",
    )
    assert (changed.id, changed.school_code, changed.status) == (school.id, "NEW1", "INACTIVE")
    restored = run(
        sessions,
        service.update_school,
        tenant.context,
        school.id,
        expected_row_version=2,
        status="ACTIVE",
    )
    assert restored.status == "ACTIVE"
    with pytest.raises(Conflict):  # the other school's code
        run(
            sessions,
            service.update_school,
            tenant.context,
            school.id,
            expected_row_version=3,
            school_code="S2",
        )


def test_concurrent_updates_do_not_overwrite_each_other(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    school_id = tenant.schools[0].id
    barrier = Barrier(2)
    outcomes: list[str] = []

    def rename(name: str) -> None:
        barrier.wait(10)
        try:
            run(
                sessions,
                service.update_school,
                tenant.context,
                school_id,
                expected_row_version=1,
                display_name=name,
            )
            outcomes.append("saved")
        except ConcurrentUpdate:
            outcomes.append("refused")

    threads = [Thread(target=rename, args=(name,)) for name in ("First", "Second")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(outcomes) == ["refused", "saved"]
    assert run(sessions, repository.get_school, tenant.context, school_id).row_version == 2


@pytest.mark.parametrize(
    "values",
    [
        {"school_code": " "},
        {"school_code": "x" * 41},
        {"legal_name": ""},
        {"display_name": "x" * 201},
        {"status": "CANCELLED"},
    ],
)
def test_invalid_input_is_rejected(sessions: Sessions, values: dict) -> None:
    tenant = make_tenant(sessions, "A")
    with pytest.raises(InvalidInput):
        run(
            sessions,
            service.update_school,
            tenant.context,
            tenant.schools[0].id,
            expected_row_version=1,
            **values,
        )


def test_service_refuses_a_session_with_an_open_transaction(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    with sessions() as session:
        repository.list_schools(session, tenant.context)
        with pytest.raises(RuntimeError, match="no open transaction"):
            service.create_campus(session, tenant.context, name="Late")
