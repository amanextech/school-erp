"""The one way services write.

Lock order, followed everywhere so that writers cannot deadlock each other:
organization rows (ascending id), then user account, then school, then campus.
Locking reads come before the first ordinary read, so that what is read afterwards
includes whatever the previous lock holder committed.

Nothing is retried automatically: the caller learns of a conflict, reloads, and
decides. A retry would have to re-run authorization and could repeat a change.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.errors import ConcurrentUpdate, Conflict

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
        if error.orig.args[0] not in RETRYABLE:
            raise
        raise ConcurrentUpdate("The data was busy; try again.") from error
