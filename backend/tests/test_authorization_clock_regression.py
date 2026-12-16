"""Acceptance tests for the authorization clock (design revision 2 and its two safeguards).

A test "world" holds true time and a monotonic clock that advance together; the time
source reports true time plus whatever error the test gives it. Nothing sleeps except the
latency and lock tests. Restore tests take and replay a real ``mariadb-dump``.
"""

from __future__ import annotations

import os
import re
import statistics
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.authz import clock as clocks
from app.authz import clock_admin, repository
from app.authz import service as authz
from app.authz.access import resolve
from app.authz.workspaces import has_ambiguous_multi_school_scope
from app.errors import AccessDenied
from app.organizations import service as organizations
from tests import org_support as sup
from tests.org_support import Sessions

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

APP = Path(__file__).resolve().parents[1] / "app"
MIGRATION = APP.parent / "migrations" / "versions" / "0035_authorization_clock.py"
SECOND = timedelta(seconds=1)
MICRO = timedelta(microseconds=1)
DELTA = timedelta(seconds=2)  # g + 2 * maximum error
ERROR = 0.05


class World:
    """True time, the monotonic clock and a time source that reads them."""

    name = "test"
    forward_only = False

    def __init__(self, now: datetime, error: float = ERROR):
        self.now, self.mono, self.error = now, 1000.0, error
        self.offset = timedelta()
        self.failing = False

    def advance(self, seconds: float | timedelta) -> None:
        step = seconds if isinstance(seconds, timedelta) else timedelta(seconds=seconds)
        self.now += step
        self.mono += step.total_seconds()

    def move_to(self, moment: datetime) -> None:
        self.advance(moment - self.now)

    def read(self, connection=None) -> clocks.Reading:
        if self.failing:
            raise clocks.TimeUnavailable("test source is down")
        return clocks.Reading(self.now + self.offset, self.error)


def reset_row(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER IF EXISTS authorization_clock_no_rewind")
        connection.exec_driver_sql(
            "INSERT IGNORE INTO authorization_clock VALUES (1, '2000-01-01', '2000-01-01')"
        )
        connection.exec_driver_sql(
            "UPDATE authorization_clock SET started_through = '2000-01-01',"
            " ended_through = '2000-01-01' WHERE id = 1"
        )
        connection.exec_driver_sql(clock_admin.NO_REWIND)


@pytest.fixture(autouse=True)
def fresh_row(migrator_engine: Engine):
    reset_row(migrator_engine)
    clocks.set_clock(None)
    yield
    clocks.set_clock(None)
    reset_row(migrator_engine)


class Instance:
    """One application instance: its own clock, memory and witness file."""

    def __init__(self, world: World, witness: Path | None):
        self.world, self.witness = world, witness
        self.clock = clocks.AuthorizationClock(
            world, monotonic=lambda: world.mono, witness_path=witness
        )

    def use(self) -> "Instance":
        clocks._clock = self.clock
        return self

    def restarted(self) -> "Instance":
        return Instance(self.world, self.witness).use()


@pytest.fixture
def world(sessions: Sessions) -> World:
    return World(sup.sql(sessions, "SELECT UTC_TIMESTAMP(6)")[0][0])


@pytest.fixture
def node(world: World, tmp_path: Path) -> Instance:
    return Instance(world, tmp_path / "witness.json").use()


def can(sessions: Sessions, context, permission: str = "role.view") -> bool:
    with sessions() as session:
        return resolve(session, context).school_filter(permission) != frozenset()


def marks(sessions: Sessions) -> tuple[datetime, datetime]:
    row = sup.sql(sessions, "SELECT started_through, ended_through FROM authorization_clock")[0]
    return row.started_through, row.ended_through


def aware(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC)


class Setup:
    def __init__(self, sessions: Sessions, label: str = "Clock"):
        self.sessions = sessions
        self.tenant = sup.make_tenant(sessions, label)
        self.role = sup.make_role(
            sessions, self.tenant, "TEMP",
            ["school.view", "role.view", "campus.view", "campus.manage"],
        )

    def person(self, name: str = "temp", *, starts_at=None, ends_at=None):
        person = sup.make_person(self.sessions, self.tenant, name)
        dates = {}
        if starts_at is not None:
            dates["starts_at"] = aware(starts_at)
        if ends_at is not None:
            dates["ends_at"] = aware(ends_at)
        person.assignment = sup.give(
            self.sessions, self.tenant.context, person, self.role, **dates
        )
        return person

    def write(self, person, code: str) -> bool:
        try:
            sup.run(
                self.sessions, organizations.create_campus, person.context,
                campus_code=code, name=code,
            )
        except AccessDenied:
            return False
        return True


# -- AC-01 to AC-03: periods ---------------------------------------------------


@pytest.mark.parametrize("error", [0.0, 0.05, 0.45])
def test_ac01_ac03_a_scheduled_grant_is_never_early_and_starts_within_delta(
    sessions: Sessions, tmp_path: Path, world: World, error: float
) -> None:
    world.error = error
    first = Instance(world, tmp_path / "a.json").use()
    setup = Setup(sessions)
    starts = world.now + 100 * SECOND
    person = setup.person(starts_at=starts)
    second = Instance(world, tmp_path / "b.json")

    for moment in (world.now, starts - DELTA, starts - MICRO, starts - MICRO + timedelta(seconds=error)):
        world.move_to(max(moment, world.now))
        for node in (first, second):
            node.use()
            assert not can(sessions, person.context), (moment, error)
    world.failing = True  # unverified: still not early
    assert not can(sessions, person.context)
    second.restarted()
    assert not can(sessions, person.context)

    world.failing = False
    world.move_to(starts + DELTA)
    for node in (first, second.restarted()):
        node.use()
        assert can(sessions, person.context)


def test_ac02_ac03_ac05_a_time_limited_grant_is_never_late(
    sessions: Sessions, node: Instance, world: World
) -> None:
    setup = Setup(sessions)
    ends = world.now + 100 * SECOND
    person = setup.person(ends_at=ends)
    assert can(sessions, person.context)

    world.move_to(ends - DELTA)
    assert can(sessions, person.context), "not refused more than delta early"
    assert setup.write(person, "IN-TIME")

    # The database session clock has no say (AC-05).
    for shift in (-86400, -30, -2, 2, 30, 86400):
        with database_clock(sessions, shift) as session:
            assert resolve(session, person.context).school_filter("role.view") != frozenset()

    for moment in (ends, ends + MICRO, ends + 3600 * SECOND):
        world.move_to(moment)
        assert not can(sessions, person.context)
        assert not setup.write(person, "LATE")
    for shift in (-86400, -30, -2, 2, 30, 86400):
        with database_clock(sessions, shift) as session:
            assert resolve(session, person.context).school_filter("role.view") == frozenset()
    assert sup.sql(sessions, "SELECT COUNT(*) FROM campus WHERE campus_code = 'LATE'")[0][0] == 0


@contextmanager
def database_clock(sessions: Sessions, seconds: int):
    with sessions.kw["bind"].connect() as connection:
        connection.exec_driver_sql(f"SET @@timestamp = UNIX_TIMESTAMP(SYSDATE(6)) + ({seconds})")
        connection.commit()
        try:
            with Session(bind=connection, expire_on_commit=False) as session:
                yield session
        finally:
            connection.rollback()
            connection.exec_driver_sql("SET @@timestamp = DEFAULT")
            connection.commit()


# -- AC-04: no revival ---------------------------------------------------------


def test_ac04_an_ended_grant_stays_ended(
    sessions: Sessions, tmp_path: Path, node: Instance, world: World
) -> None:
    setup = Setup(sessions)
    ends = world.now + 60 * SECOND
    person = setup.person(ends_at=ends)
    world.move_to(ends + SECOND)
    assert not can(sessions, person.context)

    # A second instance, a restart and a restart without a witness, all with a source
    # that is wrong by ten minutes in the past.
    world.offset = timedelta(minutes=-10)
    for other in (Instance(world, tmp_path / "b.json").use(), node.restarted(),
                  Instance(world, None).use()):
        other.use()
        assert not can(sessions, person.context)

    world.offset = timedelta()
    world.failing = True
    node.restarted()
    assert not can(sessions, person.context)
    world.failing = False
    world.advance(20)
    assert not can(sessions, person.context)


# -- AC-06 to AC-10: verification states ---------------------------------------


def test_ac06_a_disagreeing_reading_suspends_until_three_agree(
    sessions: Sessions, node: Instance, world: World
) -> None:
    setup = Setup(sessions)
    person = setup.person(ends_at=world.now + timedelta(days=30))
    assert can(sessions, person.context)
    before = marks(sessions)

    world.offset = timedelta(hours=1)  # the source jumps
    world.advance(11)
    assert not can(sessions, person.context)
    assert node.clock.bounds() is None and node.clock.degraded
    assert marks(sessions) == before, "a disputed time must not move the marks"

    world.offset = timedelta()  # and jumps back: still a disagreement
    world.advance(11)
    assert not can(sessions, person.context)
    for _ in range(2):
        world.advance(16)
        can(sessions, person.context)
    assert can(sessions, person.context), "three agreeing readings over 30 seconds"
    assert not node.clock.degraded


def test_ac07_ac09_start_without_a_verified_time(
    sessions: Sessions, node: Instance, world: World
) -> None:
    setup = Setup(sessions)
    ends = world.now + timedelta(days=30)
    temporary = setup.person("temporary", ends_at=ends)
    permanent = setup.person("permanent")

    world.failing = True
    node.restarted()
    assert not can(sessions, temporary.context)
    assert can(sessions, permanent.context)
    assert can(sessions, setup.tenant.context), "the administrator keeps access"
    assert clocks.is_degraded()

    other = sup.make_person(sessions, setup.tenant, "new")
    for dates in ({"ends_at": aware(ends)}, {"starts_at": aware(ends)}):
        with pytest.raises(clocks.TimeUnverified):
            sup.give(sessions, setup.tenant.context, other, setup.role, **dates)
    granted = sup.give(sessions, setup.tenant.context, other, setup.role)
    assert can(sessions, other.context), "an open-ended grant works at once"
    sup.run(sessions, authz.revoke_assignment, setup.tenant.context, assignment_id=granted.id)
    assert not can(sessions, other.context)

    world.failing = False
    world.advance(11)
    assert can(sessions, temporary.context), "recovery needs no action"
    assert not clocks.is_degraded()


def test_ac08_holdover_lasts_until_the_error_bound_is_exceeded(
    sessions: Sessions, node: Instance, world: World
) -> None:
    setup = Setup(sessions)
    person = setup.person(ends_at=world.now + timedelta(days=30))
    assert can(sessions, person.context)

    world.failing = True
    world.advance(800)  # 0.05 + 800 * 0.0005 = 0.45 s
    assert can(sessions, person.context)
    world.advance(200)  # 0.55 s
    assert not can(sessions, person.context)


def test_ac10_an_unusable_row_fails_closed_and_is_not_recreated(
    sessions: Sessions, node: Instance, world: World, migrator_engine: Engine
) -> None:
    setup = Setup(sessions)
    person = setup.person(ends_at=world.now + timedelta(days=30))
    permanent = setup.person("permanent")

    # A write that cannot complete.
    with migrator_engine.connect() as holder:
        holder.execute(text("SELECT * FROM authorization_clock WHERE id = 1 FOR UPDATE"))
        world.advance(3600)
        assert not can(sessions, person.context)
        holder.rollback()
    assert can(sessions, person.context)

    # A missing row.
    with migrator_engine.begin() as connection:
        connection.exec_driver_sql("DROP TRIGGER authorization_clock_no_delete")
        connection.exec_driver_sql("DELETE FROM authorization_clock")
    try:
        assert not can(sessions, person.context)
        assert not can(sessions, permanent.context)
        assert sup.sql(sessions, "SELECT COUNT(*) FROM authorization_clock")[0][0] == 0
    finally:
        with migrator_engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER authorization_clock_no_delete BEFORE DELETE ON authorization_clock"
                " FOR EACH ROW SIGNAL SQLSTATE '45000'"
                " SET MESSAGE_TEXT = 'authorization_clock row cannot be deleted'"
            )


# -- AC-11 to AC-13: the row ---------------------------------------------------


def test_ac11_concurrent_instances_and_restarts(
    sessions: Sessions, tmp_path: Path, world: World
) -> None:
    Instance(world, None).use()
    setup = Setup(sessions)
    person = setup.person()
    nodes = [Instance(world, tmp_path / f"{n}.json") for n in range(4)]
    failures: list[str] = []
    seen: list[tuple[datetime, datetime]] = []

    def work(node: Instance) -> None:
        for _ in range(25):
            with sessions() as session:
                found = node.clock.marks(session)
            if not found.verified:
                failures.append("unverified")
            seen.append((found.started_through, found.ended_through))

    for _round in range(3):
        threads = [threading.Thread(target=work, args=(node,)) for node in nodes]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        world.advance(5)
    assert not failures
    for _ in range(50):
        nodes = [node.restarted() for node in nodes[:1]]
        assert can(sessions, person.context)
    started, ended = marks(sessions)
    assert started <= world.now
    assert ended <= world.now + timedelta(seconds=1 + ERROR)


@pytest.mark.parametrize("fixture", ["app_engine", "authority_engine"])
def test_ac12_a_writer_can_only_raise_the_marks(request: pytest.FixtureRequest, fixture: str) -> None:
    engine: Engine = request.getfixturevalue(fixture)
    for statement in (
        "UPDATE authorization_clock SET started_through = '1999-01-01'",
        "UPDATE authorization_clock SET ended_through = '1999-01-01'",
        "UPDATE authorization_clock SET id = 2",
        "DELETE FROM authorization_clock",
        "INSERT INTO authorization_clock VALUES (1, '2000-01-01', '2000-01-01')",
        "DROP TRIGGER authorization_clock_no_rewind",
        "CREATE TRIGGER x BEFORE UPDATE ON authorization_clock FOR EACH ROW SET @x = 1",
    ):
        with pytest.raises(DBAPIError), engine.begin() as connection:
            connection.exec_driver_sql(statement)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE authorization_clock SET started_through = '2000-01-02', ended_through = '2000-01-02'"
        )


def test_ac13_the_migrator_can_manage_the_guard(migrator_engine: Engine) -> None:
    reset_row(migrator_engine)
    with migrator_engine.connect() as connection:
        found = set(connection.exec_driver_sql(
            "SELECT TRIGGER_NAME FROM information_schema.TRIGGERS"
            " WHERE EVENT_OBJECT_TABLE = 'authorization_clock'"
            " AND TRIGGER_SCHEMA = DATABASE()"
        ).scalars())
    assert found == {"authorization_clock_no_rewind", "authorization_clock_no_delete"}
    assert clock_admin.NO_REWIND.strip() in MIGRATION.read_text(encoding="utf-8")


# -- AC-14: reset --------------------------------------------------------------


def test_ac14_reset_after_a_faulty_source_revives_nothing(
    sessions: Sessions, node: Instance, world: World
) -> None:
    setup = Setup(sessions)
    person = setup.person(ends_at=world.now + timedelta(days=2))
    world.offset = timedelta(days=3)  # a faulty source, accepted at start
    node.restarted()
    assert not can(sessions, person.context)

    world.offset = timedelta()
    faulty = marks(sessions)
    repaired = node.restarted()
    assert not can(sessions, person.context)
    with sessions.kw["info"]["migrator"]() as session:
        assert clock_admin.reset(session, repaired.clock) == 1
    assert marks(sessions)[1] < faulty[1]
    repaired.restarted()
    assert not can(sessions, person.context)
    status = sup.sql(sessions, "SELECT status FROM role_assignment WHERE id = :i", i=person.assignment.id)
    assert status[0][0] == "REVOKED"
    assert can(sessions, setup.person("after", ends_at=world.now + timedelta(days=1)).context)


# -- AC-15 and AC-16: configuration and chrony ---------------------------------


def test_ac15_production_requires_chrony_and_a_witness() -> None:
    for name in ("production", "staging"):
        with pytest.raises(RuntimeError):
            clocks.build_clock({"SCHOOL_ERP_ENV": name})  # no witness
        with pytest.raises(RuntimeError):
            clocks.build_clock({"SCHOOL_ERP_ENV": name, "SCHOOL_ERP_TIME_SOURCE": "development",
                                "SCHOOL_ERP_AUTHZ_CLOCK_WITNESS": "w.json"})
        built = clocks.build_clock({"SCHOOL_ERP_ENV": name, "SCHOOL_ERP_AUTHZ_CLOCK_WITNESS": "w.json"})
        assert built.source.name == "chrony"
    with pytest.raises(RuntimeError):
        clocks.build_clock({"SCHOOL_ERP_TIME_SOURCE": "test"})
    assert clocks.build_clock({}).source.name == "development"


def chrony_line(now: float, **changes) -> str:
    fields = dict(ref_id="A29FC87B", name="time.example", stratum="3", reference=f"{now - 30:.9f}",
                  offset="0.000012", last="0.000001", rms="0.000020", frequency="-12.3",
                  residual="0.001", skew="0.01", delay="0.012000", dispersion="0.000500",
                  interval="64.3", leap="Normal")
    fields.update(changes)
    return ",".join(fields.values()) + "\n"


@pytest.mark.parametrize(
    "changes",
    [
        {"leap": "Not synchronised"},
        {"leap": "Insert second"},
        {"ref_id": "7F7F0101"},
        {"stratum": "0"},
        {"reference": "1000.0"},
        {"dispersion": "0.6"},
        {"offset": "-0.7"},
    ],
    ids=["unsynchronised", "leap", "local", "stratum", "stale", "dispersion", "offset"],
)
def test_ac16_chrony_output_that_cannot_be_trusted(changes: dict) -> None:
    now = 1_800_000_000.0
    source = clocks.ChronyTimeSource(wall=lambda: now)
    source._output = lambda: chrony_line(now, **changes)
    clock = clocks.AuthorizationClock(source)
    clock.verify()
    assert clock.bounds() is None


def test_ac16_trusted_chrony_output() -> None:
    now = 1_800_000_000.0
    source = clocks.ChronyTimeSource(wall=lambda: now)
    source._output = lambda: chrony_line(now)
    reading = source.read()
    assert reading.time == datetime.fromtimestamp(now, UTC).replace(tzinfo=None)
    assert reading.error == pytest.approx(0.000012 + 0.006 + 0.0005)
    for command in (("chronyc-is-not-installed",),):
        with pytest.raises(clocks.TimeUnavailable):
            clocks.ChronyTimeSource(command).read()


# -- AC-17: one place decides --------------------------------------------------


def test_ac17_no_assignment_period_is_compared_outside_the_clock() -> None:
    compared = re.compile(r"(RoleAssignment|model)\.(starts|ends)_at\s*(<|>|==|!=|\.is_)")
    direct = {
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if compared.search(path.read_text(encoding="utf-8"))
    }
    assert direct == {"authz/clock.py"}


def test_the_original_failure_and_every_reader(sessions: Sessions, node: Instance, world: World) -> None:
    """The administrator's own call that failed, after the source and database clocks move back."""
    setup = Setup(sessions)
    principal = sup.make_principal(sessions, setup.tenant, "principal", 0)
    org_id = setup.tenant.organization.id

    with database_clock(sessions, -30) as session:
        assert repository.list_role_assignments(session, setup.tenant.context)
        assert resolve(session, principal.context).school_filter("role.view") != frozenset()
        assert authz.count_administrators(session, org_id) == 1
        assert authz.holds_administrator_role(session, org_id, setup.tenant.admin.user_id)
        assert not has_ambiguous_multi_school_scope(
            session, user_id=principal.user_id, organization_id=org_id
        )


# -- AC-18: cost ---------------------------------------------------------------


def test_ac18_latency_and_write_rate(sessions: Sessions, record_property) -> None:
    clock = clocks.get_clock()
    with sessions() as session:
        clock.marks(session)
        engine = clocks.clock_engine(session.get_bind().engine)
    writes: list[str] = []

    def count(_c, _cursor, statement, *_a):
        if statement.startswith("UPDATE authorization_clock"):
            writes.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    durations: list[float] = []
    try:
        start = time.monotonic()
        while time.monotonic() - start < 6:
            with sessions() as session:
                before = time.perf_counter()
                assert clock.marks(session).verified
                durations.append((time.perf_counter() - before) * 1000)
        elapsed = time.monotonic() - start
    finally:
        event.remove(engine, "before_cursor_execute", count)
    quantiles = statistics.quantiles(durations, n=100)
    record_property("calls", len(durations))
    record_property("p50_ms", round(quantiles[49], 3))
    record_property("p95_ms", round(quantiles[94], 3))
    record_property("writes_per_second", round(len(writes) / elapsed, 3))
    print(f"calls={len(durations)} p50={quantiles[49]:.3f}ms p95={quantiles[94]:.3f}ms"
          f" writes={len(writes)} in {elapsed:.1f}s")
    assert len(writes) <= elapsed + 2
    assert quantiles[94] < 50


# -- safeguard 1: development mode ---------------------------------------------


class StepBackSource(clocks.DatabaseTimeSource):
    """The development source, reading a database clock that the test has stepped."""

    def __init__(self, world: World):
        self.world = world

    def read(self, connection) -> clocks.Reading:
        return clocks.Reading(self.world.now + self.world.offset, 0.0)


def test_development_mode_ignores_a_backward_step(
    sessions: Sessions, tmp_path: Path, world: World
) -> None:
    def build() -> clocks.AuthorizationClock:
        clocks._clock = clocks.AuthorizationClock(
            StepBackSource(world), monotonic=lambda: world.mono, witness_path=tmp_path / "dev.json"
        )
        return clocks._clock

    build()
    setup = Setup(sessions)
    ended = setup.person("ended", ends_at=world.now + 60 * SECOND)
    running = setup.person("running", ends_at=world.now + 120 * SECOND)
    world.advance(61)
    assert not can(sessions, ended.context)

    world.offset = timedelta(seconds=-600)  # while running
    world.advance(11)
    assert not can(sessions, ended.context)
    assert can(sessions, running.context)
    world.advance(60)
    assert not can(sessions, running.context), "it ends on time although the clock is behind"

    build()  # and across a restart
    assert not can(sessions, ended.context)
    assert not can(sessions, running.context)
    assert can(sessions, setup.tenant.context)


def test_development_source_with_the_real_database_clock(sessions: Sessions) -> None:
    clock = clocks.AuthorizationClock(clocks.DatabaseTimeSource())
    engine = sessions.kw["bind"]
    with engine.connect() as connection:
        clock.verify(connection)
    before = clock.bounds()
    with database_clock(sessions, -3600) as session:
        clock.verify(session.connection())
    after = clock.bounds()
    assert before and after and after[0] >= before[0]


# -- safeguard 2: backup restoration -------------------------------------------


def mariadb_client(command: str) -> None:
    assert os.environ.get("SCHOOL_ERP_DISPOSABLE") == "1"
    subprocess.run(
        ["docker", "exec", os.environ["SCHOOL_ERP_CONTAINER"], "sh", "-c",
         f"MYSQL_PWD=$(cat $MARIADB_ROOT_PASSWORD_FILE) exec {command}"],
        check=True, capture_output=True, timeout=120,
    )


@pytest.mark.parametrize("witness", ["kept", "lost"])
def test_restoring_a_backup_revives_no_expired_grant(
    sessions: Sessions, tmp_path: Path, node: Instance, world: World, witness: str
) -> None:
    database = sessions.kw["bind"].url.database
    setup = Setup(sessions)
    ends = world.now + 60 * SECOND
    person = setup.person(ends_at=ends)
    assert can(sessions, person.context)
    before = marks(sessions)
    mariadb_client(f"mariadb-dump -uroot --single-transaction --result-file=/tmp/clock.sql {database}")

    world.move_to(ends + SECOND)
    assert not can(sessions, person.context)
    mariadb_client(f"mariadb -uroot {database} < /tmp/clock.sql")
    assert marks(sessions) == before, "the dump really rewound the marks"

    if witness == "kept":
        # The strongest case: the source is also behind the end; only the witness knows.
        world.offset = timedelta(seconds=-30)
        restored = node.restarted()
    else:
        # A new host: a verified time alone must refuse what has expired.
        restored = Instance(world, tmp_path / "new-host.json").use()
    assert not can(sessions, person.context)
    if witness == "kept":
        assert marks(sessions)[1] >= ends, "the witness raised the marks again"

    world.offset = timedelta()
    operator = Instance(world, restored.witness)  # the recovery command is its own process
    with sessions.kw["info"]["migrator"]() as session:
        assert clock_admin.recover(session, operator.clock) == 1
    # Now no clock or mark can bring it back.
    reset_row(sessions.kw["info"]["migrator"].kw["bind"])
    world.offset = timedelta(days=-1)
    Instance(world, None).use()
    assert not can(sessions, person.context)
    triggers = sup.sql(
        sessions,
        "SELECT COUNT(*) FROM information_schema.TRIGGERS"
        " WHERE EVENT_OBJECT_TABLE = 'authorization_clock' AND TRIGGER_SCHEMA = DATABASE()",
    )[0][0]
    assert triggers == 2


def test_recovery_needs_a_verified_time(sessions: Sessions, node: Instance, world: World) -> None:
    world.failing = True
    with sessions.kw["info"]["migrator"]() as session:
        with pytest.raises(clock_admin.Unverified):
            clock_admin.recover(session, node.clock)
        with pytest.raises(clock_admin.Unverified):
            clock_admin.reset(session, node.clock)
    assert clock_admin.main(["reset"]) == 2


# -- the command line and the running application ------------------------------


def test_recover_from_the_command_line(sessions: Sessions, capsys: pytest.CaptureFixture) -> None:
    setup = Setup(sessions)
    person = setup.person(ends_at=sup.sql(sessions, "SELECT UTC_TIMESTAMP(6)")[0][0] + timedelta(days=1))
    sup.sql(
        sessions,
        "UPDATE role_assignment SET starts_at = '2000-01-01', ends_at = '2000-01-02' WHERE id = :i",
        i=person.assignment.id,
    )
    assert clock_admin.main(["recover"]) == 0
    assert "recover: 1 lapsed" in capsys.readouterr().out
    audit = sup.sql(
        sessions,
        "SELECT actor_type, action_code FROM audit_event WHERE subject_kind = 'role_assignment'"
        " AND subject_id = :i ORDER BY id DESC LIMIT 1",
        i=person.assignment.id,
    )[0]
    assert tuple(audit) == ("SYSTEM", "role_assignment.lapsed_closed")


def test_health_reports_an_unverified_time(
    sessions: Sessions, node: Instance, world: World
) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as client:
        node.use()
        assert can(sessions, Setup(sessions).tenant.context)
        assert client.get("/api/v1/health").json() == {"status": "ok"}
        world.failing = True
        node.restarted()
        can(sessions, Setup(sessions, "Again").tenant.context)
        assert client.get("/api/v1/health").json() == {
            "status": "degraded", "authorization_time": "unverified"
        }
