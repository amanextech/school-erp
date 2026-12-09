from datetime import date, datetime

import pytest
from org_support import Sessions, assign, make_tenant, race, run, start
from sqlalchemy import Engine, text

from app.organizations import repository, service
from app.errors import Conflict, InvalidInput, NotFound

pytestmark = pytest.mark.integration


def _history(sessions: Sessions, tenant, **filters):
    return run(sessions, repository.list_assignments, tenant.context, **filters)


def _end(sessions: Sessions, tenant, row, day: str, school: int = 0):
    return run(
        sessions,
        service.end_assignment,
        tenant.context,
        school_id=tenant.schools[school].id,
        assignment_id=row.id,
        ends_on=date.fromisoformat(day),
    )


def test_many_to_many(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    assign(sessions, tenant, 0, 0, "2026-04-01")
    assign(sessions, tenant, 0, 1, "2026-04-01")  # one school, two campuses
    assign(sessions, tenant, 1, 0, "2026-04-01")  # one campus, two schools
    assert len(_history(sessions, tenant, school_id=tenant.schools[0].id)) == 2
    assert len(_history(sessions, tenant, campus_id=tenant.campuses[0].id)) == 2


@pytest.mark.parametrize(
    "start, end",
    [
        ("2026-04-01", "2027-04-01"),  # identical
        ("2026-06-01", "2026-07-01"),  # inside
        ("2026-01-01", "2028-01-01"),  # around
        ("2026-01-01", "2026-04-02"),  # overlaps the first day
        ("2027-03-31", "2028-01-01"),  # overlaps the last day
        ("2026-06-01", None),  # open-ended from inside
        ("2025-01-01", None),  # open-ended from before
    ],
)
def test_overlapping_periods_are_refused(sessions: Sessions, start: str, end) -> None:
    tenant = make_tenant(sessions, "A")
    assign(sessions, tenant, 0, 0, "2026-04-01", "2027-04-01")
    with pytest.raises(Conflict):
        assign(sessions, tenant, 0, 0, start, end)
    assert len(_history(sessions, tenant)) == 1


def test_adjacent_periods_are_allowed(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    assign(sessions, tenant, 0, 0, "2026-04-01", "2027-04-01")
    assign(sessions, tenant, 0, 0, "2027-04-01")  # ends_on is exclusive
    assign(sessions, tenant, 0, 0, "2025-04-01", "2026-04-01")
    assert [row.starts_on.year for row in _history(sessions, tenant)] == [2025, 2026, 2027]


def test_ending_keeps_the_row_and_allows_a_later_one(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    row = assign(sessions, tenant, 0, 0, "2026-04-01")
    ended = _end(sessions, tenant, row, "2026-10-01")
    assert (ended.id, ended.ends_on, ended.status) == (row.id, date(2026, 10, 1), "ACTIVE")
    assign(sessions, tenant, 0, 0, "2027-01-01")
    assert [item.id for item in _history(sessions, tenant)][0] == row.id
    assert len(_history(sessions, tenant)) == 2


def test_an_end_date_only_moves_earlier(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    row = assign(sessions, tenant, 0, 0, "2026-04-01", "2027-04-01")
    for day in ("2027-04-01", "2028-01-01"):
        with pytest.raises(Conflict):
            _end(sessions, tenant, row, day)
    with pytest.raises(InvalidInput):
        _end(sessions, tenant, row, "2026-04-01")
    assert _end(sessions, tenant, row, "2026-12-01").ends_on == date(2026, 12, 1)


def test_cancelling_voids_without_deleting(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    row = assign(sessions, tenant, 0, 0, "2026-04-01")
    cancelled = run(
        sessions,
        service.cancel_assignment,
        tenant.context,
        school_id=tenant.schools[0].id,
        assignment_id=row.id,
    )
    assert cancelled.status == "CANCELLED"
    assign(sessions, tenant, 0, 0, "2026-04-01")  # the corrected entry
    assert sorted(item.status for item in _history(sessions, tenant)) == ["ACTIVE", "CANCELLED"]
    with pytest.raises(Conflict):
        _end(sessions, tenant, row, "2026-10-01")


def test_assignment_must_be_addressed_through_its_own_school(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    row = assign(sessions, tenant, 0, 0, "2026-04-01")
    with pytest.raises(NotFound):
        _end(sessions, tenant, row, "2026-10-01", school=1)


@pytest.mark.parametrize("kind", ["school", "campus"])
def test_inactive_parent_takes_no_new_assignment(sessions: Sessions, kind: str) -> None:
    tenant = make_tenant(sessions, "A")
    update = service.update_school if kind == "school" else service.update_campus
    record = tenant.schools[0] if kind == "school" else tenant.campuses[0]
    run(sessions, update, tenant.context, record.id, expected_row_version=1, status="INACTIVE")
    with pytest.raises(Conflict):
        assign(sessions, tenant, 0, 0, "2026-04-01")


def test_invalid_dates_are_rejected(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    for start, end in [("2026-04-01", "2026-04-01"), ("2026-04-01", "2026-03-01")]:
        with pytest.raises(InvalidInput):
            assign(sessions, tenant, 0, 0, start, end)
    with pytest.raises(InvalidInput):
        run(
            sessions,
            service.assign_campus,
            tenant.context,
            school_id=tenant.schools[0].id,
            campus_id=tenant.campuses[0].id,
            starts_on=datetime(2026, 4, 1, 12, 0),
        )


# --- Concurrency ---


def test_a_waiting_writer_sees_what_the_lock_holder_committed(
    sessions: Sessions, app_engine: Engine
) -> None:
    tenant = make_tenant(sessions, "A")
    school_id, campus_id = tenant.schools[0].id, tenant.campuses[0].id
    outcome: list[object] = []

    def attempt() -> None:
        try:
            assign(sessions, tenant, 0, 0, "2026-06-01", "2026-09-01")
            outcome.append("saved")
        except Exception as error:
            outcome.append(error)

    with app_engine.connect() as holder:
        holder.execute(text("SELECT id FROM school WHERE id = :id FOR UPDATE"), {"id": school_id})
        thread = start(attempt)
        thread.join(1.5)
        assert thread.is_alive(), "the second writer did not wait for the school lock"
        # A closed period, so only the service's overlap check can catch the clash.
        holder.execute(
            text(
                "INSERT INTO school_campus_assignment (organization_id, school_id, campus_id,"
                " starts_on, ends_on, status, row_version)"
                " VALUES (:o, :s, :c, '2026-04-01', '2027-04-01', 'ACTIVE', 1)"
            ),
            {"o": tenant.organization.id, "s": school_id, "c": campus_id},
        )
        holder.commit()
    thread.join(30)
    assert len(outcome) == 1 and type(outcome[0]) is Conflict, outcome
    assert len(_history(sessions, tenant)) == 1


@pytest.mark.parametrize("attempt_number", range(3))
def test_simultaneous_overlapping_requests_save_exactly_one(
    sessions: Sessions, attempt_number: int
) -> None:
    tenant = make_tenant(sessions, "A")
    periods = [(f"2026-0{month}-01", "2027-01-01") for month in range(1, 7)]
    outcomes = race(
        [lambda p=period: assign(sessions, tenant, 0, 0, *p) for period in periods]
    )
    assert outcomes == ["Conflict"] * 5 + ["saved"]
    assert len(_history(sessions, tenant)) == 1


def test_different_schools_can_share_a_campus_simultaneously(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    outcomes = race(
        [lambda s=school: assign(sessions, tenant, s, 0, "2026-04-01") for school in (0, 1)]
    )
    assert outcomes == ["saved", "saved"]
