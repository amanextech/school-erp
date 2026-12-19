"""The one way services write.

Lock order, followed everywhere so that writers cannot deadlock each other:
organization rows (ascending id), then user account, then school, then campus.
Where a sign-in session is involved, its row is locked before anything that hangs from it.
Locking reads come before the first ordinary read, so that what is read afterwards
includes whatever the previous lock holder committed.

Ordinary ``service_transaction`` blocks do not retry automatically. Explicit callers of
``run_with_transient_retry`` may opt into bounded retry (with short backoff) for idempotent
whole-transaction recovery on MariaDB transient concurrency errors (1020, 1205, 1213).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import time
from typing import TypeVar

from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.errors import ConcurrentUpdate, Conflict, TransientConflict

_T = TypeVar("_T")

DUPLICATE_KEY = 1062
# Record changed since read, lock wait timeout, deadlock.
RETRYABLE = frozenset({1020, 1205, 1213})


def authority_operation(function):
    """Marks a service that writes authority data.

    Callers must give it a session of the authority database identity; with the
    ordinary application identity the database itself refuses the write.
    """
    function.requires_authority = True
    return function


@contextmanager
def service_transaction(session: Session) -> Iterator[None]:
    """One service call: one transaction, committed here or rolled back."""
    if session.in_transaction():
        raise RuntimeError("Service changes need a session with no open transaction.")
    try:
        with session.begin():
            yield
    except StaleDataError as error:
        raise ConcurrentUpdate("The record was changed by someone else.") from error
    except IntegrityError as error:
        if error.orig.args[0] != DUPLICATE_KEY:
            raise
        raise Conflict("A record with the same code or an open duplicate exists.") from error
    except OperationalError as error:
        if not error.orig or not error.orig.args or error.orig.args[0] not in RETRYABLE:
            raise
        raise TransientConflict("The data was busy; try again.") from error


def run_with_transient_retry(
    session: Session,
    fn: Callable[[], _T],
    *,
    max_attempts: int = 3,
) -> _T:
    """Execute ``fn`` inside ``service_transaction`` with bounded retry on ``TransientConflict``.

    Only MariaDB transient concurrency codes in ``RETRYABLE`` (1020, 1205, 1213) are retried;
    each failed attempt is rolled back by ``service_transaction`` before restarting ``fn`` cleanly.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1.")
    for attempt in range(1, max_attempts + 1):
        try:
            with service_transaction(session):
                return fn()
        except TransientConflict:
            if attempt == max_attempts:
                raise
            time.sleep(min(0.05, 0.005 * (2 ** (attempt - 1))))
    raise AssertionError("unreachable")
