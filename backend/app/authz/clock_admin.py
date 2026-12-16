"""Operator commands for the authorization clock. Both use the migration account.

    python -m app.authz.clock_admin recover
        Run after every backup restore or database failover. Raises the marks to the
        verified time and records every lapsed assignment as revoked, so its expiry no
        longer depends on any clock.

    python -m app.authz.clock_admin reset --application-stopped
        Only when a faulty time source pushed the marks into the future. Revokes every
        assignment already treated as ended, then lowers the marks to the verified time.
        Also delete the witness file on every other application host before restarting.
"""

from __future__ import annotations

import argparse
import sys
import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.audit import models as audit_models
from app.authz.clock import GRANULARITY, AuthorizationClock, assignment_lapsed, build_clock
from app.authz.models import RoleAssignment
from app.db.config import migrator_settings
from app.db.engine import create_database_engine
from app.db.safety import UnsafeTargetError, validate_migration_target

NO_REWIND = """
CREATE TRIGGER authorization_clock_no_rewind BEFORE UPDATE ON authorization_clock FOR EACH ROW
IF NEW.id <> OLD.id OR NEW.started_through < OLD.started_through
   OR NEW.ended_through < OLD.ended_through THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'authorization_clock marks cannot be lowered';
END IF
"""


class Unverified(RuntimeError):
    pass


def _close_ended(session: Session, ended_through) -> int:
    """Record every assignment that is over as revoked, with an audit event for each."""
    lapsed = session.scalars(
        select(RoleAssignment).where(
            RoleAssignment.status == "ACTIVE", assignment_lapsed(ended_through)
        )
    ).all()
    correlation = str(uuid.uuid4())
    for item in lapsed:
        item.status = "REVOKED"
        session.add(
            audit_models.AuditEvent(
                organization_id=item.organization_id,
                school_id=item.school_id,
                actor_type="SYSTEM",
                actor_id=None,
                action_code="role_assignment.lapsed_closed",
                subject_kind="role_assignment",
                subject_id=item.id,
                outcome=audit_models.SUCCESS,
                correlation_id=correlation,
            )
        )
    session.commit()
    return len(lapsed)


def recover(session: Session, clock: AuthorizationClock) -> int:
    marks = clock.marks(session)
    if not marks.verified:
        raise Unverified("The time is not verified; nothing was changed.")
    return _close_ended(session, marks.ended_through)


def reset(session: Session, clock: AuthorizationClock) -> int:
    """Lower the marks to the verified time. The application must be stopped."""
    with session.get_bind().connect() as connection:
        clock.verify(connection)
    bounds = clock.bounds()
    if bounds is None:
        raise Unverified("The time is not verified; nothing was changed.")
    lower, upper = bounds
    row = session.execute(text("SELECT ended_through FROM authorization_clock WHERE id = 1")).one()
    known = clock.witness
    known.load()
    # Revoke first: what was treated as ended must not come back once the marks fall.
    closed = _close_ended(session, max(row.ended_through, known.ended_through or row.ended_through))
    with session.get_bind().connect() as connection:
        connection.exec_driver_sql("DROP TRIGGER IF EXISTS authorization_clock_no_rewind")
        try:
            connection.execute(
                text(
                    "UPDATE authorization_clock SET started_through = :lower,"
                    " ended_through = :upper WHERE id = 1"
                ),
                {"lower": lower, "upper": upper + GRANULARITY},
            )
            connection.commit()
        finally:
            connection.exec_driver_sql(NO_REWIND)
    known.clear()
    return closed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.authz.clock_admin", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("recover")
    commands.add_parser("reset").add_argument("--application-stopped", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "reset" and not args.application_stopped:
        print("Stop the application, then pass --application-stopped.", file=sys.stderr)
        return 2

    settings = migrator_settings()
    try:
        validate_migration_target(settings)
    except UnsafeTargetError as error:
        print(f"Refusing to administer an unexpected database: {error}", file=sys.stderr)
        return 2

    clock = build_clock()
    engine = create_database_engine(settings, pooled=False)
    try:
        with Session(engine, expire_on_commit=False) as session:
            action = recover if args.command == "recover" else reset
            print(f"{args.command}: {action(session, clock)} lapsed assignment(s) recorded as revoked.")
    except Unverified as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
