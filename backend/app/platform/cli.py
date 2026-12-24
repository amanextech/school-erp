"""Local administrative tool for platform operators.

    python -m app.platform.cli bootstrap --email owner@example.test
    python -m app.platform.cli add-operator --email x@example.test --role PLATFORM_SUPPORT
    python -m app.platform.cli set-operator-status --user-id 7 --status INACTIVE
    python -m app.platform.cli grant-role --user-id 7 --role PLATFORM_SECURITY
    python -m app.platform.cli revoke-role --user-id 7 --role PLATFORM_SECURITY
    python -m app.platform.cli activate-owner --user-id 1 --username platform.owner
    python -m app.platform.cli activate-operator --user-id 7 --username legal.editor
    python -m app.platform.cli set-operator-name --user-id 7 --first-name Asha --last-name Rao

Needs the migration identity in the environment, so only someone who administers
the database can run it.

``activate-owner`` (OWNER-ACTIVATION-001) sets the bootstrapped Platform Owner's
username and password once. The password is read from a hidden prompt (entered twice),
or from standard input with ``--password-stdin`` for automated disposable runs; it is
never accepted as a command-line argument. Platform authority stays withheld until the
owner verifies the login email through the normal contact verification in the app.

``activate-operator`` (PLATFORM-ACCOUNT-001) does the same, once, for an operator
holding any active platform role (for example a Legal Editor added with
``add-operator``). It grants no role and never verifies the email.

``set-operator-name`` (GROUP-C-PLATFORM-OPERATIONS-001) corrects one operator's first
and last name, audited; ``bootstrap`` and ``add-operator`` accept the same two options
so new operators are provisioned with a display name.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy.orm import Session

from app.audit.models import DENIED
from app.authn.account_security import (
    end_all_sessions,
    record_revocation_attempt,
    revoke_account_sessions,
)
from app.db.transaction import service_transaction
from app.db.config import migrator_settings
from app.db.engine import create_database_engine
from app.db.safety import UnsafeTargetError, validate_migration_target
from app.errors import ServiceError
from app.platform import admin


def _read_password(from_stdin: bool) -> str | None:
    """The new password from stdin or a hidden prompt; never echoed or logged."""
    if from_stdin:
        # Decode as utf-8-sig: Windows PowerShell pipes a byte-order mark ahead of the text,
        # which would otherwise become an invisible first character of the password.
        stream = getattr(sys.stdin, "buffer", None)
        line = stream.readline().decode("utf-8-sig") if stream else sys.stdin.readline().lstrip("﻿")
        password = line.rstrip("\r\n")
    else:
        if not sys.stdin.isatty():
            print("Refused: run interactively or pass --password-stdin.", file=sys.stderr)
            return None
        password = getpass.getpass("New password: ")
        if getpass.getpass("Repeat the password: ") != password:
            print("Refused: the passwords do not match.", file=sys.stderr)
            return None
    if not password:
        print("Refused: an empty password is not allowed.", file=sys.stderr)
        return None
    return password


def _revoke(session: Session, args) -> int:
    """AUTH-028 incident response. Counts only: no account details are printed."""
    if args.command == "revoke-all-sessions":
        if args.confirm != "REVOKE-ALL-SESSIONS":
            with service_transaction(session):
                record_revocation_attempt(
                    session, user_id=None, incident=args.incident, outcome=DENIED
                )
            print("Refused: confirmation phrase does not match.", file=sys.stderr)
            return 1
        result = end_all_sessions(session, incident=args.incident)
    else:
        result = revoke_account_sessions(session, user_id=args.user_id, incident=args.incident)
    print("OK: " + ", ".join(f"{key}={value}" for key, value in result.items()))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.platform.cli", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("bootstrap")
    first.add_argument("--email", required=True)
    add = commands.add_parser("add-operator")
    add.add_argument("--email", required=True)
    add.add_argument("--role", required=True)
    for named in (first, add):
        named.add_argument("--first-name")
        named.add_argument("--last-name")
    rename = commands.add_parser("set-operator-name")
    rename.add_argument("--user-id", type=int, required=True)
    rename.add_argument("--first-name", required=True)
    rename.add_argument("--last-name", required=True)
    status = commands.add_parser("set-operator-status")
    status.add_argument("--user-id", type=int, required=True)
    status.add_argument("--status", required=True)
    for name in ("grant-role", "revoke-role"):
        change = commands.add_parser(name)
        change.add_argument("--user-id", type=int, required=True)
        change.add_argument("--role", required=True)
    # AUTH-028 incident response. Both end sessions, workspace tokens and recovery links.
    revoke = commands.add_parser("revoke-sessions")
    revoke.add_argument("--user-id", type=int, required=True)
    revoke.add_argument("--incident", required=True, help="Incident reference, not free text.")
    everyone = commands.add_parser("revoke-all-sessions")
    everyone.add_argument("--confirm", required=True, help="Type REVOKE-ALL-SESSIONS.")
    everyone.add_argument("--incident", required=True, help="Incident reference, not free text.")
    for name in ("activate-owner", "activate-operator"):
        activate = commands.add_parser(name)
        activate.add_argument("--user-id", type=int, required=True)
        activate.add_argument("--username", required=True)
        activate.add_argument(
            "--password-stdin",
            action="store_true",
            help="Read the password from the first line of standard input (no prompt).",
        )
    args = parser.parse_args(argv)

    password: str | None = None
    if args.command in ("activate-owner", "activate-operator"):
        password = _read_password(args.password_stdin)
        if password is None:
            return 1

    settings = migrator_settings()
    try:
        validate_migration_target(settings)
    except UnsafeTargetError as error:
        print(f"Refusing to administer an unexpected database: {error}", file=sys.stderr)
        return 2

    engine = create_database_engine(settings, pooled=False)
    try:
        with Session(engine, expire_on_commit=False) as session:
            if args.command in ("revoke-sessions", "revoke-all-sessions"):
                return _revoke(session, args)
            if args.command == "bootstrap":
                operator = admin.bootstrap(
                    session,
                    login_email=args.email,
                    first_name=args.first_name,
                    last_name=args.last_name,
                )
            elif args.command == "add-operator":
                operator = admin.add_operator(
                    session,
                    login_email=args.email,
                    role_code=args.role,
                    first_name=args.first_name,
                    last_name=args.last_name,
                )
            elif args.command == "set-operator-name":
                operator = admin.set_operator_name(
                    session,
                    user_id=args.user_id,
                    first_name=args.first_name,
                    last_name=args.last_name,
                )
            elif args.command == "activate-owner":
                operator = admin.activate_owner_credentials(
                    session, user_id=args.user_id, username=args.username, password=password
                )
            elif args.command == "activate-operator":
                operator = admin.activate_operator_credentials(
                    session, user_id=args.user_id, username=args.username, password=password
                )
            elif args.command == "set-operator-status":
                operator = admin.set_operator_status(
                    session, user_id=args.user_id, status=args.status
                )
            else:
                change = (
                    admin.grant_operator_role
                    if args.command == "grant-role"
                    else admin.revoke_operator_role
                )
                operator = change(session, user_id=args.user_id, role_code=args.role)
    except ServiceError as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    # Identifiers only: no email or other personal data in logs.
    print(f"OK: operator user id {operator.user_id}, status {operator.status or 'ACTIVE'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
