"""Local administrative tool for platform operators.

    python -m app.platform.cli bootstrap --email owner@example.test
    python -m app.platform.cli add-operator --email x@example.test --role PLATFORM_SUPPORT
    python -m app.platform.cli set-operator-status --user-id 7 --status INACTIVE
    python -m app.platform.cli grant-role --user-id 7 --role PLATFORM_SECURITY
    python -m app.platform.cli revoke-role --user-id 7 --role PLATFORM_SECURITY
    python -m app.platform.cli activate-owner --user-id 1 --username platform.owner

Needs the migration identity in the environment, so only someone who administers
the database can run it.

``activate-owner`` (OWNER-ACTIVATION-001) sets the bootstrapped Platform Owner's
username and password once. The password is read from a hidden prompt (entered twice),
or from standard input with ``--password-stdin`` for automated disposable runs; it is
never accepted as a command-line argument. Platform authority stays withheld until the
owner verifies the login email through the normal contact verification in the app.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy.orm import Session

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
        password = getpass.getpass("New owner password: ")
        if getpass.getpass("Repeat the password: ") != password:
            print("Refused: the passwords do not match.", file=sys.stderr)
            return None
    if not password:
        print("Refused: an empty password is not allowed.", file=sys.stderr)
        return None
    return password


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.platform.cli", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("bootstrap").add_argument("--email", required=True)
    add = commands.add_parser("add-operator")
    add.add_argument("--email", required=True)
    add.add_argument("--role", required=True)
    status = commands.add_parser("set-operator-status")
    status.add_argument("--user-id", type=int, required=True)
    status.add_argument("--status", required=True)
    for name in ("grant-role", "revoke-role"):
        change = commands.add_parser(name)
        change.add_argument("--user-id", type=int, required=True)
        change.add_argument("--role", required=True)
    activate = commands.add_parser("activate-owner")
    activate.add_argument("--user-id", type=int, required=True)
    activate.add_argument("--username", required=True)
    activate.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the password from the first line of standard input (no prompt).",
    )
    args = parser.parse_args(argv)

    password: str | None = None
    if args.command == "activate-owner":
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
            if args.command == "bootstrap":
                operator = admin.bootstrap(session, login_email=args.email)
            elif args.command == "add-operator":
                operator = admin.add_operator(session, login_email=args.email, role_code=args.role)
            elif args.command == "activate-owner":
                operator = admin.activate_owner_credentials(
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
