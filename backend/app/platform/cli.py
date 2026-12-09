"""Local administrative tool for platform operators.

    python -m app.platform.cli bootstrap --email owner@example.test
    python -m app.platform.cli add-operator --email x@example.test --role PLATFORM_SUPPORT
    python -m app.platform.cli set-operator-status --user-id 7 --status INACTIVE
    python -m app.platform.cli grant-role --user-id 7 --role PLATFORM_SECURITY
    python -m app.platform.cli revoke-role --user-id 7 --role PLATFORM_SECURITY

Needs the migration identity in the environment, so only someone who administers
the database can run it. It creates no password or token: operators cannot sign in
until Milestone 1B.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy.orm import Session

from app.db.config import migrator_settings
from app.db.engine import create_database_engine
from app.errors import ServiceError
from app.platform import admin

# Local environments only, as for migrations. Widen deliberately.
ALLOWED_DATABASES = frozenset({"school_erp_dev", "school_erp_test"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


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
    args = parser.parse_args(argv)

    settings = migrator_settings()
    if settings.database not in ALLOWED_DATABASES or settings.host not in LOOPBACK_HOSTS:
        print("Refusing to administer an unexpected database.", file=sys.stderr)
        return 2

    engine = create_database_engine(settings, pooled=False)
    try:
        with Session(engine, expire_on_commit=False) as session:
            if args.command == "bootstrap":
                operator = admin.bootstrap(session, login_email=args.email)
            elif args.command == "add-operator":
                operator = admin.add_operator(session, login_email=args.email, role_code=args.role)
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
