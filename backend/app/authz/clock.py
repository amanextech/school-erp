"""The time role assignments are judged against.

The database clock can be stepped, so it is not trusted to decide whether an assignment
has started or ended. A time source gives a time with a known error; between readings the
process counts forward on a monotonic clock that cannot be stepped. From that come two
bounds: ``lower`` (true time has certainly reached it) and ``upper`` (true time has
certainly not passed it). One database row holds their high-water marks:

* ``started_through`` - an assignment may be effective only if it starts at or before this;
* ``ended_through``   - an assignment ending at or before this is over.

Both only ever rise (database triggers refuse anything else), so nothing starts early and
nothing that was treated as ended comes back.

Without a verified time, time-limited assignments are not honoured. Open-ended ones that
started before the last verified time still are, so administrators keep access.

Restoring a backup rewinds the marks. Three safeguards apply: a verified time is past the
end of anything that expired; each instance remembers the marks it has seen, in memory and
in a witness file kept outside the database, and raises them again; and
``python -m app.authz.clock_admin recover`` records lapsed assignments as revoked. Run the
last after every restore.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
import threading
import time
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

from sqlalchemy import Engine, create_engine, false, or_, text, true
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.authz.models import RoleAssignment
from app.errors import Conflict

logger = logging.getLogger("school_erp.authz.clock")

GRANULARITY = timedelta(seconds=1)  # g: how often the marks move, and the end margin
MAX_ERROR = 0.5  # seconds; a time with a wider error is not verified
VERIFY_INTERVAL = 10.0  # seconds between readings of the time source
DRIFT = 0.0005  # allowance for the monotonic clock, seconds per second
RECOVERY_READINGS = 3  # consecutive agreeing readings needed after a disagreement
RECOVERY_SPAN = 30.0  # seconds those readings must cover
WITNESS_LOCK_TIMEOUT = 5.0  # seconds to wait for another process to finish with the witness


class TimeUnverified(Conflict):
    """A time-limited or scheduled assignment was asked for without a verified time."""

    default_reason = "TIME_UNVERIFIED"


class TimeUnavailable(Exception):
    """The time source cannot vouch for a time."""


@dataclass(frozen=True)
class Reading:
    time: datetime  # naive UTC, as stored
    error: float  # seconds


class TimeSource(Protocol):
    name: str
    # A forward-only source states no error; later readings can only move time forward.
    forward_only: bool

    def read(self, connection) -> Reading: ...


class DatabaseTimeSource:
    """Development and test only: the database clock, never allowed to run backwards."""

    name = "development"
    forward_only = True

    def read(self, connection) -> Reading:
        if connection is None:
            raise TimeUnavailable("no database connection")
        return Reading(connection.exec_driver_sql("SELECT UTC_TIMESTAMP(6)").scalar_one(), 0.0)


def _parse_chrony_tracking(output: str, now: float, max_reference_age: float) -> Reading:
    """Validate and convert a 14-field ``chronyc -c tracking`` CSV line into a ``Reading``."""
    fields = output.strip().split(",")
    if len(fields) != 14:
        raise TimeUnavailable("unrecognised chrony output")
    try:
        stratum = int(fields[2])
        reference, offset = float(fields[3]), float(fields[4])
        root_delay, root_dispersion = float(fields[10]), float(fields[11])
    except ValueError as error:
        raise TimeUnavailable("unrecognised chrony output") from error
    leap = fields[13].strip()
    if leap != "Normal":
        raise TimeUnavailable(f"chrony leap status is {leap!r}")
    if fields[0] in ("00000000", "7F7F0101") or not 0 < stratum < 16:
        raise TimeUnavailable("chrony is not synchronised to an outside source")
    error_bound = abs(offset) + root_delay / 2 + root_dispersion
    if not -error_bound <= now - reference <= max_reference_age:
        raise TimeUnavailable("chrony's reference time is stale")
    return Reading(datetime.fromtimestamp(now, UTC).replace(tzinfo=None), error_bound)


class ChronyTimeSource:
    """Production: what the host's chrony says about the host clock.

    Deployment must give chrony at least three authenticated (NTS) sources. The stated
    error is deliberately wide: the outstanding correction is added to it, not applied.
    """

    name = "chrony"
    forward_only = False
    max_reference_age = 3600.0

    def __init__(self, command: tuple[str, ...] = ("chronyc", "-c", "tracking"), wall=time.time):
        self.command = command
        self.wall = wall

    def _output(self) -> str:
        return subprocess.run(
            self.command, capture_output=True, text=True, timeout=2, check=True
        ).stdout

    def read(self, connection=None) -> Reading:
        try:
            output = self._output()
            now = self.wall()
        except (OSError, subprocess.SubprocessError) as error:
            raise TimeUnavailable(f"chrony did not answer: {type(error).__name__}") from error
        return _parse_chrony_tracking(output, now, self.max_reference_age)


class ChronySocketTimeSource:
    """Production: read restricted ``chronyc -c tracking`` output from a Unix domain socket.

    Avoids exposing the host ``chronyc`` control socket or binary to the application container.
    Enforces connection/read timeouts, bounded payload size, and the exact same tracking
    validation semantics as ``ChronyTimeSource``.
    """

    name = "chrony"
    forward_only = False
    max_reference_age = 3600.0
    max_payload_bytes = 4096

    def __init__(
        self,
        socket_path: str | Path,
        *,
        timeout: float = 2.0,
        wall=time.time,
    ):
        self.socket_path = str(socket_path)
        self.timeout = timeout
        self.wall = wall

    def _output(self) -> str:
        import socket
        import stat

        path = Path(self.socket_path)
        if not path.is_absolute():
            raise TimeUnavailable("chrony tracking socket path must be absolute")
        if not path.exists():
            raise TimeUnavailable("chrony tracking socket is missing")
        try:
            mode = path.stat().st_mode
        except OSError as error:
            raise TimeUnavailable(f"chrony tracking socket inaccessible: {type(error).__name__}") from error
        if not stat.S_ISSOCK(mode):
            raise TimeUnavailable("chrony tracking path is not a Unix socket")

        af_unix = getattr(socket, "AF_UNIX", None)
        if af_unix is None:
            raise TimeUnavailable("Unix domain sockets are not supported on this platform")

        chunks: list[bytes] = []
        total = 0
        try:
            with socket.socket(af_unix, socket.SOCK_STREAM) as sock:
                sock.settimeout(self.timeout)
                sock.connect(self.socket_path)
                while True:
                    chunk = sock.recv(1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > self.max_payload_bytes:
                        raise TimeUnavailable("chrony tracking socket payload exceeded limit")
                    chunks.append(chunk)
        except TimeUnavailable:
            raise
        except (OSError, TimeoutError) as error:
            raise TimeUnavailable(f"chrony tracking socket did not answer: {type(error).__name__}") from error

        if not chunks:
            raise TimeUnavailable("chrony tracking socket returned no data")
        try:
            return b"".join(chunks).decode("utf-8")
        except UnicodeDecodeError as error:
            raise TimeUnavailable("chrony tracking socket returned non-UTF-8 data") from error

    def read(self, connection=None) -> Reading:
        try:
            output = self._output()
            now = self.wall()
        except TimeUnavailable:
            raise
        except (OSError, TimeoutError) as error:
            raise TimeUnavailable(f"chrony tracking socket did not answer: {type(error).__name__}") from error
        return _parse_chrony_tracking(output, now, self.max_reference_age)


def default_monotonic() -> float:
    """Counts time spent suspended where the platform offers it."""
    boottime = getattr(time, "CLOCK_BOOTTIME", None)
    return time.monotonic() if boottime is None else time.clock_gettime(boottime)


def _lock_file(handle) -> None:
    """Exclusive between processes and between open handles. OSError when not obtained."""
    deadline = time.monotonic() + WITNESS_LOCK_TIMEOUT
    while True:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def _unlock_file(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class Witness:
    """A copy of the marks outside the database, so a restored backup cannot rewind them.

    Threads share one instance and processes share one file. Every write happens under a
    lock on both and starts by merging what the file already holds, so it never lowers it.
    """

    def __init__(self, path: Path | None):
        self.path = path
        self.started_through: datetime | None = None
        self.ended_through: datetime | None = None
        self._stored: tuple[datetime, datetime] | None = None  # what the file last held
        self._loaded = path is None
        self._lock = threading.RLock()

    @contextmanager
    def _exclusive(self) -> Iterator[None]:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path.with_name(self.path.name + ".lock"), "a+b") as handle:
                _lock_file(handle)
                try:
                    yield
                finally:
                    _unlock_file(handle)

    def _read(self) -> None:
        """Merge the file into memory. A damaged file raises: it must not be ignored."""
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._stored = None
            return
        found = (
            datetime.fromisoformat(stored["started_through"]),
            datetime.fromisoformat(stored["ended_through"]),
        )
        self._merge(*found)
        self._stored = found

    def _write(self) -> None:
        current = (self.started_through, self.ended_through)
        descriptor, temporary = tempfile.mkstemp(
            dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "started_through": current[0].isoformat(),
                        "ended_through": current[1].isoformat(),
                    },
                    handle,
                )
                handle.flush()
                os.fsync(handle.fileno())
            for attempt in range(5):
                try:
                    os.replace(temporary, self.path)
                    break
                except PermissionError:  # Windows: something outside has the file open
                    if attempt == 4:
                        raise
                    time.sleep(0.02)
        finally:
            Path(temporary).unlink(missing_ok=True)
        self._stored = current

    def load(self) -> None:
        with self._lock:
            if self._loaded:
                return
            with self._exclusive():
                self._read()
            self._loaded = True

    def _merge(self, started: datetime, ended: datetime) -> None:
        if self.started_through is None or started > self.started_through:
            self.started_through = started
        if self.ended_through is None or ended > self.ended_through:
            self.ended_through = ended

    def record(self, started: datetime, ended: datetime, *, refresh: bool = False) -> bool:
        """Keep the marks. False when they could not be made durable; memory still has them.

        ``refresh`` reads the file even when nothing moved here: another process may know more.
        A write that failed is tried again by the next call.
        """
        with self._lock:
            self._merge(started, ended)
            if self.path is None:
                return True
            if not refresh and self._stored == (self.started_through, self.ended_through):
                return True
            try:
                with self._exclusive():
                    self._read()
                    if self._stored != (self.started_through, self.ended_through):
                        self._write()
            except (OSError, ValueError, KeyError) as error:
                logger.error("the clock witness cannot be kept: %s", type(error).__name__)
                return False
            return True

    def clear(self) -> None:
        """Forget the marks. Only for the operator's reset."""
        with self._lock:
            if self.path is not None:
                with self._exclusive():
                    self.path.unlink(missing_ok=True)
            self.started_through = self.ended_through = self._stored = None


@dataclass(frozen=True)
class Marks:
    started_through: datetime | None
    ended_through: datetime | None
    verified: bool


UNKNOWN = Marks(None, None, False)


@dataclass(frozen=True)
class _Anchor:
    time: datetime
    error: float
    at: float  # monotonic instant


_engines: weakref.WeakKeyDictionary[Engine, Engine] = weakref.WeakKeyDictionary()
_engines_lock = threading.Lock()


def clock_engine(engine: Engine) -> Engine:
    """A small autocommit pool beside ``engine``, with the same account.

    The marks are read and raised outside the request's transaction: its snapshot would be
    stale, and writing the row inside it would serialise requests.
    """
    with _engines_lock:
        found = _engines.get(engine)
        if found is None:
            found = create_engine(
                engine.url,
                isolation_level="AUTOCOMMIT",
                pool_size=2,
                max_overflow=4,
                pool_timeout=5,
                pool_pre_ping=True,
                pool_recycle=1800,
                hide_parameters=True,
                connect_args={
                    "connect_timeout": 5,
                    "read_timeout": 5,
                    "write_timeout": 5,
                    "init_command": "SET time_zone = '+00:00', innodb_lock_wait_timeout = 2",
                },
            )
            _engines[engine] = found
        return found


_READ = text("SELECT started_through, ended_through FROM authorization_clock WHERE id = 1")
_RAISE = text(
    "UPDATE authorization_clock SET started_through = GREATEST(started_through, :started),"
    " ended_through = GREATEST(ended_through, :ended) WHERE id = 1"
)


class AuthorizationClock:
    def __init__(
        self,
        source: TimeSource,
        *,
        monotonic: Callable[[], float] = default_monotonic,
        witness_path: Path | None = None,
    ):
        self.source = source
        self.monotonic = monotonic
        self.witness = Witness(witness_path)
        self._anchor: _Anchor | None = None
        self._candidates: list[_Anchor] = []  # non-empty while recovering from a disagreement
        self._attempted: float | None = None
        self._lock = threading.RLock()
        self._reported: bool | None = None
        self._stop: threading.Event | None = None

    # -- the time source -------------------------------------------------------

    def _carried(self, anchor: _Anchor, at: float) -> Reading:
        elapsed = max(0.0, at - anchor.at)
        drift = 0.0 if self.source.forward_only else DRIFT * elapsed
        return Reading(anchor.time + timedelta(seconds=elapsed), anchor.error + drift)

    def verify(self, connection=None) -> None:
        """Take one reading. A failure keeps what is already known, whose error then grows."""
        with self._lock:
            self._attempted = self.monotonic()
            try:
                reading = self.source.read(connection)
            except (TimeUnavailable, SQLAlchemyError) as error:
                logger.warning("time source %s unavailable: %s", self.source.name, error)
                return
            at = self.monotonic()
            found = _Anchor(reading.time, reading.error, at)
            if self.source.forward_only:
                if self._anchor is None or reading.time >= self._carried(self._anchor, at).time:
                    self._anchor = found
                return
            previous = self._candidates[-1] if self._candidates else self._anchor
            if previous is None:
                self._anchor = found
                return
            expected = self._carried(previous, at)
            apart = abs((reading.time - expected.time).total_seconds())
            if apart > reading.error + expected.error:
                logger.error(
                    "time source %s disagrees with elapsed time by %.3f s;"
                    " time-limited assignments are suspended", self.source.name, apart,
                )
                self._anchor, self._candidates = None, [found]
            elif not self._candidates:
                self._anchor = found
            else:
                self._candidates.append(found)
                if (
                    len(self._candidates) >= RECOVERY_READINGS
                    and at - self._candidates[0].at >= RECOVERY_SPAN
                ):
                    self._anchor, self._candidates = found, []
                    logger.warning("time source %s agrees again", self.source.name)

    def bounds(self) -> tuple[datetime, datetime] | None:
        """(certainly reached, certainly not passed), or None without a verified time."""
        with self._lock:
            if self._anchor is None:
                return None
            now = self._carried(self._anchor, self.monotonic())
            if now.error > MAX_ERROR:
                return None
            error = timedelta(seconds=now.error)
            return now.time - error, now.time + error

    def _due(self) -> bool:
        return self._attempted is None or self.monotonic() - self._attempted >= VERIFY_INTERVAL

    def start(self, startup_timeout: float = 30.0) -> None:
        """Verify before serving, then keep verifying, so requests do not wait for the source."""
        if self.source.forward_only or self._stop is not None:
            return  # the development source is read on the connection that needs it
        deadline = time.monotonic() + startup_timeout
        self.verify()
        while self.bounds() is None and time.monotonic() < deadline:
            time.sleep(1.0)
            self.verify()
        if self.bounds() is None:
            logger.error("starting without a verified time; time-limited assignments are suspended")
        self._stop = threading.Event()
        stop = self._stop

        def keep_verifying() -> None:
            while not stop.wait(VERIFY_INTERVAL):
                self.verify()

        threading.Thread(target=keep_verifying, name="authz-clock", daemon=True).start()

    def stop(self) -> None:
        if self._stop is not None:
            self._stop.set()
            self._stop = None

    # -- the marks -------------------------------------------------------------

    def marks(self, session: Session) -> Marks:
        """The marks to judge assignments by now, raised first if the time has moved on."""
        engine = clock_engine(session.get_bind().engine)
        try:
            with engine.connect() as connection:
                if self._stop is None and self._due():
                    self.verify(connection)
                result = self._marks(connection)
        except (SQLAlchemyError, OSError, ValueError, KeyError) as error:
            logger.error("the authorization clock cannot be used: %s", type(error).__name__)
            result = UNKNOWN
        self._report(result.verified)
        return result

    def _marks(self, connection) -> Marks:
        row = connection.execute(_READ).one_or_none()
        if row is None:  # never recreated here: that would reset the marks
            logger.error("the authorization clock row is missing")
            return UNKNOWN
        self.witness.load()
        started = max(row.started_through, self.witness.started_through or row.started_through)
        ended = max(row.ended_through, self.witness.ended_through or row.ended_through)
        raise_needed = behind = started > row.started_through or ended > row.ended_through
        if raise_needed:
            logger.error("the database marks are behind the witness (restored backup?); raising them")
        bounds = self.bounds()
        if bounds is not None and bounds[1] < started - GRANULARITY:
            logger.error("the time source is behind what is known to have passed")
            bounds = None
        if bounds is not None:
            lower, upper = bounds
            if upper > ended or lower >= started + GRANULARITY:
                started, ended = max(started, lower), max(ended, upper + GRANULARITY)
                raise_needed = True
        if raise_needed:
            connection.execute(_RAISE, {"started": started, "ended": ended})
            current = connection.execute(_READ).one()
            started, ended = current.started_through, current.ended_through
        durable = self.witness.record(started, ended, refresh=behind)
        if self.witness.started_through > started or self.witness.ended_through > ended:
            # Another process had recorded more: the database must not stay behind it.
            started = max(started, self.witness.started_through)
            ended = max(ended, self.witness.ended_through)
            connection.execute(_RAISE, {"started": started, "ended": ended})
        # Without a durable witness a restore could bring back what expires from here on,
        # so time-limited assignments are not honoured; the marks themselves still count.
        return Marks(started, ended, bounds is not None and durable)

    def _report(self, verified: bool) -> None:
        if verified != self._reported:
            if not verified:
                logger.error("authorization time is UNVERIFIED")
            elif self._reported is not None:
                logger.warning("authorization time is verified again")
            self._reported = verified

    @property
    def degraded(self) -> bool:
        return self._reported is False


# -- the process's clock -------------------------------------------------------

_clock: AuthorizationClock | None = None


def _witness_path(env) -> Path | None:
    configured = env.get("SCHOOL_ERP_AUTHZ_CLOCK_WITNESS", "").strip()
    if configured:
        return Path(configured)
    name = "-".join(
        env.get(key, "") or "default"
        for key in ("SCHOOL_ERP_DB_HOST", "SCHOOL_ERP_DB_PORT", "SCHOOL_ERP_DB_NAME")
    )
    return Path.home() / ".school-erp" / f"authz-clock-{name}.json"


def build_clock(env=None) -> AuthorizationClock:
    """From the environment. Production refuses anything but chrony and needs a witness path."""
    from app.authn.config import STRICT_ENVIRONMENTS

    env = os.environ if env is None else env
    strict = (env.get("SCHOOL_ERP_ENV", "").strip().lower() or "development") in STRICT_ENVIRONMENTS
    chosen = env.get("SCHOOL_ERP_TIME_SOURCE", "").strip().lower() or (
        "chrony" if strict else "development"
    )
    if chosen not in ("chrony", "development"):
        raise RuntimeError(f"Unknown SCHOOL_ERP_TIME_SOURCE: {chosen!r}")
    if strict and chosen != "chrony":
        raise RuntimeError("Production requires the chrony time source.")
    if strict and not env.get("SCHOOL_ERP_AUTHZ_CLOCK_WITNESS", "").strip():
        raise RuntimeError(
            "Production requires SCHOOL_ERP_AUTHZ_CLOCK_WITNESS: a file on durable storage"
            " that is not part of the database or its backups."
        )
    if chosen == "chrony":
        socket_path = env.get("SCHOOL_ERP_CHRONY_TRACKING_SOCKET", "").strip()
        if socket_path:
            raw_timeout = env.get("SCHOOL_ERP_CHRONY_SOCKET_TIMEOUT", "").strip()
            timeout = 2.0
            if raw_timeout:
                try:
                    timeout = float(raw_timeout)
                except ValueError as error:
                    raise RuntimeError(
                        "SCHOOL_ERP_CHRONY_SOCKET_TIMEOUT must be a positive number."
                    ) from error
                if timeout <= 0:
                    raise RuntimeError(
                        "SCHOOL_ERP_CHRONY_SOCKET_TIMEOUT must be a positive number."
                    )
            source = ChronySocketTimeSource(socket_path, timeout=timeout)
        else:
            source = ChronyTimeSource()
    else:
        source = DatabaseTimeSource()
    return AuthorizationClock(source, witness_path=_witness_path(env))


def get_clock() -> AuthorizationClock:
    global _clock
    if _clock is None:
        _clock = build_clock()
    return _clock


def set_clock(clock: AuthorizationClock | None) -> None:
    """Replace the process's clock (tests)."""
    global _clock
    if _clock is not None:
        _clock.stop()
    _clock = clock


def is_degraded() -> bool:
    return _clock is not None and _clock.degraded


def current_marks(session: Session) -> Marks:
    return get_clock().marks(session)


# -- the conditions every assignment check uses --------------------------------


def assignment_started(marks: Marks):
    if marks.started_through is None:
        return false()
    return RoleAssignment.starts_at <= marks.started_through


def assignment_not_ended(marks: Marks):
    """Not known to be over. For duplicate checks only; this grants nothing."""
    if marks.ended_through is None:
        return true()
    return or_(RoleAssignment.ends_at.is_(None), RoleAssignment.ends_at > marks.ended_through)


def assignment_lapsed(ended_through: datetime):
    """Treated as over: what may be recorded as revoked."""
    return RoleAssignment.ends_at <= ended_through


def assignment_unexpired(marks: Marks):
    if not marks.verified or marks.ended_through is None:
        return RoleAssignment.ends_at.is_(None)
    return assignment_not_ended(marks)


def assignment_overlaps(starts_at: datetime, ends_at: datetime | None) -> tuple:
    """Stored appointments that share time with the period, each end exclusive.

    Compares periods with each other, not with the current time; it grants nothing.
    """
    ends_later = or_(RoleAssignment.ends_at.is_(None), RoleAssignment.ends_at > starts_at)
    if ends_at is None:
        return (ends_later,)
    return ends_later, RoleAssignment.starts_at < ends_at


def assignment_in_force(marks: Marks) -> tuple:
    """The two conditions every grant of authority must meet."""
    return assignment_started(marks), assignment_unexpired(marks)


def assignment_state(item, marks: Marks) -> str:
    """What an assignment row is now, for display. Grants nothing."""
    if item.status != "ACTIVE":
        return item.status
    if marks.ended_through is not None and item.ends_at is not None and item.ends_at <= marks.ended_through:
        return "EXPIRED"
    if marks.started_through is None:
        return "UNVERIFIED_TIME"
    return "SCHEDULED" if item.starts_at > marks.started_through else "ACTIVE"
