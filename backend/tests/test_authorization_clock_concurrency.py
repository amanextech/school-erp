"""The witness file under concurrency, and administrator protection when time is in doubt."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.authz import clock as clocks
from app.authz import service as authz
from app.authz.models import RoleAssignment
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_authorization_clock_regression import (  # noqa: F401  (fixtures)
    Instance,
    Setup,
    World,
    can,
    fresh_row,
    marks,
    node,
    world,
)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

BACKEND = Path(__file__).resolve().parents[1]
BASE = datetime(2030, 1, 1)


def stored(path: Path) -> tuple[datetime, datetime]:
    found = json.loads(path.read_text(encoding="utf-8"))
    return (
        datetime.fromisoformat(found["started_through"]),
        datetime.fromisoformat(found["ended_through"]),
    )


def leftovers(path: Path) -> list[Path]:
    return list(path.parent.glob("*.tmp"))


# -- threads and processes ------------------------------------------------------


def test_many_threads_on_one_instance(sessions: Sessions, node: Instance, world: World) -> None:
    person = Setup(sessions).person()
    threads, rounds = 12, 25
    failures: list[str] = []
    for _round in range(rounds):
        world.advance(2)  # the marks are due to move: every thread wants to write
        together = threading.Barrier(threads)

        def work() -> None:
            try:
                together.wait(30)
                with sessions() as session:
                    found = node.clock.marks(session)
                if not found.verified:
                    failures.append("unverified" if found.started_through else "unknown")
                if not can(sessions, person.context):
                    failures.append("refused")
            except Exception as error:  # noqa: BLE001 - reported below
                failures.append(repr(error))

        running = [threading.Thread(target=work) for _ in range(threads)]
        for thread in running:
            thread.start()
        for thread in running:
            thread.join(60)
    assert not failures, failures[:5]
    assert stored(node.witness) == marks(sessions)
    assert not leftovers(node.witness)


def test_threads_sharing_a_witness_never_lower_it(tmp_path: Path) -> None:
    path = tmp_path / "witness.json"
    witness = clocks.Witness(path)
    results: list[bool] = []

    def work(offset: int) -> None:
        for step in range(40):
            moment = BASE + timedelta(seconds=step * 16 + offset)
            results.append(witness.record(moment, moment + timedelta(seconds=1)))

    running = [threading.Thread(target=work, args=(n,)) for n in range(16)]
    for thread in running:
        thread.start()
    for thread in running:
        thread.join(120)
    highest = BASE + timedelta(seconds=39 * 16 + 15)
    assert len(results) == 640 and all(results)
    assert stored(path) == (highest, highest + timedelta(seconds=1))
    assert not leftovers(path)


WRITER = """
import sys
from datetime import datetime, timedelta
from pathlib import Path
from app.authz.clock import Witness

witness = Witness(Path(sys.argv[1]))
offset = int(sys.argv[2])
base = datetime(2030, 1, 1)
for step in range(150):
    moment = base + timedelta(seconds=step * 4 + offset)
    if not witness.record(moment, moment + timedelta(seconds=1)):
        sys.exit(1)
"""


def test_processes_sharing_a_witness_never_lower_it(tmp_path: Path) -> None:
    path = tmp_path / "witness.json"
    running = [
        subprocess.Popen([sys.executable, "-c", WRITER, str(path), str(n)], cwd=BACKEND)
        for n in range(4)
    ]
    assert [process.wait(120) for process in running] == [0, 0, 0, 0]
    highest = BASE + timedelta(seconds=149 * 4 + 3)
    assert stored(path) == (highest, highest + timedelta(seconds=1))
    assert not leftovers(path)


def test_a_process_that_knows_less_does_not_overwrite(tmp_path: Path) -> None:
    path = tmp_path / "witness.json"
    ahead, behind = BASE + timedelta(days=1), BASE
    assert clocks.Witness(path).record(ahead, ahead)
    late = clocks.Witness(path)  # never loaded: it has seen nothing higher itself
    assert late.record(behind, behind)
    assert stored(path) == (ahead, ahead)
    assert late.ended_through == ahead


def test_a_restored_database_learns_what_another_process_witnessed(
    sessions: Sessions, node: Instance, world: World
) -> None:
    with sessions() as session:
        node.clock.marks(session)
    further = world.now + timedelta(seconds=300)
    assert clocks.Witness(node.witness).record(world.now, further)  # another process
    world.advance(2)
    with sessions() as session:
        found = node.clock.marks(session)
    assert found.ended_through >= further
    assert marks(sessions)[1] >= further


# -- a witness that cannot be written ------------------------------------------


def test_a_failed_witness_write_keeps_the_marks_and_suspends_limited_grants(
    sessions: Sessions, node: Instance, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = Setup(sessions)
    limited = setup.person("limited", ends_at=world.now + timedelta(seconds=600))
    lasting = setup.person("lasting")
    assert can(sessions, limited.context) and can(sessions, lasting.context)
    before = stored(node.witness)

    def refuse() -> None:
        raise OSError("disk full")

    monkeypatch.setattr(node.clock.witness, "_write", refuse)
    world.advance(5)
    with sessions() as session:
        found = node.clock.marks(session)
    assert found != clocks.UNKNOWN and found.started_through > before[0]
    assert not found.verified
    assert not can(sessions, limited.context), "not honoured while a restore could revive it"
    assert can(sessions, lasting.context) and can(sessions, setup.tenant.context)
    assert stored(node.witness) == before

    monkeypatch.undo()  # the next call writes what could not be written
    with sessions() as session:
        assert node.clock.marks(session).verified
    assert stored(node.witness)[0] > before[0]
    assert can(sessions, limited.context)


# -- the last administrator ----------------------------------------------------


def guard(sessions: Sessions, organization_id: int) -> list[str]:
    ran: list[str] = []
    with sessions() as session, session.begin():
        with authz.keeping_an_administrator(session, [organization_id]):
            ran.append("body")
    return ran


def test_unknown_marks_refuse_before_any_change(sessions: Sessions, node: Instance) -> None:
    setup = Setup(sessions)
    org_id = setup.tenant.organization.id
    assert guard(sessions, org_id) == ["body"]
    node.witness.write_text("not a witness", encoding="utf-8")
    node.restarted()
    ran: list[str] = []
    with sessions() as session, session.begin():
        with pytest.raises(clocks.TimeUnverified):
            with authz.keeping_an_administrator(session, [org_id]):
                ran.append("body")
        with pytest.raises(clocks.TimeUnverified):
            authz.count_administrators(session, org_id)
        with pytest.raises(clocks.TimeUnverified):
            authz.lacks_administrator_without(session, org_id, setup.tenant.admin.user_id)
    assert not ran


def test_the_last_administrator_survives_marks_that_turn_unknown(
    sessions: Sessions, node: Instance, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard alone loses the marks; the caller's own access check still passes."""
    setup = Setup(sessions)
    org_id = setup.tenant.organization.id
    second = sup.make_person(sessions, setup.tenant, "second")
    role_id = sup.sql(
        sessions, "SELECT id FROM role WHERE organization_id = :o AND is_system_role", o=org_id
    )[0][0]
    with sessions() as session:
        role = session.get(authz.Role, role_id)
    second.assignment = sup.give(sessions, setup.tenant.context, second, role)
    first_id = sup.sql(
        sessions,
        "SELECT id FROM role_assignment WHERE organization_id = :o AND role_id = :r AND id <> :i",
        o=org_id, r=role_id, i=second.assignment.id,
    )[0][0]
    real, calls = authz.current_marks, []

    def then_unknown(session):
        calls.append(None)  # the first is the check that the caller is an administrator
        return real(session) if len(calls) == 1 else clocks.UNKNOWN

    monkeypatch.setattr(authz, "current_marks", then_unknown)
    with pytest.raises(clocks.TimeUnverified):
        sup.run(
            sessions, authz.revoke_assignment, second.context,
            assignment_id=first_id, refuse_system_role=False,
        )
    assert len(calls) == 2, "the guard itself refused"
    assert sup.sql(
        sessions, "SELECT status FROM role_assignment WHERE id = :i", i=first_id
    )[0][0] == "ACTIVE"


def test_unverified_time_cannot_hide_a_time_limited_last_administrator(
    sessions: Sessions, node: Instance, world: World
) -> None:
    setup = Setup(sessions)
    org_id = setup.tenant.organization.id
    admin_id = setup.tenant.admin.user_id
    assert can(sessions, setup.tenant.context)
    sup.sql(
        sessions,
        "UPDATE role_assignment SET ends_at = :e WHERE organization_id = :o",
        e=world.now + timedelta(days=1), o=org_id,
    )
    assert guard(sessions, org_id) == ["body"]
    world.failing = True
    world.advance(3600)  # the last reading has grown too wide to use
    for _ in range(2):
        with sessions() as session:
            if not node.clock.marks(session).verified:
                break
        world.advance(3600)
    with sessions() as session, session.begin():
        assert not node.clock.marks(session).verified
        assert authz.count_administrators(session, org_id) == 0
        with pytest.raises(clocks.TimeUnverified):
            with authz.keeping_an_administrator(session, [org_id]):
                pytest.fail("the change must not start")
        with pytest.raises(clocks.TimeUnverified):
            authz.lacks_administrator_without(session, org_id, admin_id)


def test_open_ended_administrators_are_protected_without_a_verified_time(
    sessions: Sessions, node: Instance, world: World
) -> None:
    setup = Setup(sessions)
    org_id = setup.tenant.organization.id
    assert guard(sessions, org_id) == ["body"]
    world.failing = True
    world.advance(3600)
    with pytest.raises(authz.LastAdministrator):
        with sessions.kw["info"]["migrator"]() as session, session.begin():
            with authz.keeping_an_administrator(session, [org_id]):
                session.execute(
                    RoleAssignment.__table__.update()
                    .where(RoleAssignment.organization_id == org_id)
                    .values(status="REVOKED")
                )
    assert guard(sessions, org_id) == ["body"]
