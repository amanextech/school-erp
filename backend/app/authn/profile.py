"""The account holder's own profile name (GROUP-C-PLATFORM-OPERATIONS-001, C1).

Operator accounts were created with only a login email (``app.platform.admin``), and
activation sets only a username and password, so their first and last names stayed
empty and every screen fell back to "Display name not set". Names are now captured at
provisioning (``admin.bootstrap`` / ``admin.add_operator``), corrected by an
administrator with ``admin.set_operator_name``, and maintained by the account holder
here.

What this changes is exactly ``first_name`` and ``last_name`` of the signed-in account:
never another account, a role, a username, a contact (email or mobile ownership stays
with contact verification), a password or a status. Every change is audited with the
before and after values in ``platform_audit_event``.
"""

from __future__ import annotations

import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import changes_between, platform_event
from app.authz.context import PlatformContext
from app.authz.models import UserAccount
from app.db.transaction import authority_operation, service_transaction
from app.errors import InvalidInput, NotFound
from app.organizations.models import ACTIVE
from app.platform.models import PlatformOperator

NAME_LIMIT = 100
# Letters and combining marks of any script, with the separators names really use.
_SEPARATORS = frozenset(" '.-\u2019")


def _name_characters(value: str) -> bool:
    if not unicodedata.category(value[0]).startswith("L"):
        return False
    return all(
        unicodedata.category(char)[0] in ("L", "M") or char in _SEPARATORS for char in value
    )


def person_name(value: object, field: str) -> str:
    """A validated first or last name: trimmed, NFKC-normalized, single-spaced."""
    if not isinstance(value, str):
        raise InvalidInput(f"{field} is required.")
    value = " ".join(unicodedata.normalize("NFKC", value).split())
    if not value:
        raise InvalidInput(f"{field} is required.")
    if len(value) > NAME_LIMIT:
        raise InvalidInput(f"{field} is longer than {NAME_LIMIT} characters.")
    if any(unicodedata.category(char) in ("Cc", "Cf", "Cs", "Co", "Cn") for char in value):
        raise InvalidInput(f"{field} contains invisible characters.")
    if not _name_characters(value):
        raise InvalidInput(
            f"{field} may contain letters, spaces, apostrophes, hyphens and full stops only."
        )
    return value


@authority_operation
def update_own_name(
    session: Session, *, user_id: int, first_name: object, last_name: object, correlation_id: str
) -> UserAccount:
    """Set the signed-in account's own first and last name; audited."""
    first = person_name(first_name, "first_name")
    last = person_name(last_name, "last_name")
    with service_transaction(session):
        account = session.scalar(
            select(UserAccount).where(UserAccount.id == user_id).with_for_update()
        )
        if account is None or account.account_status != ACTIVE:
            raise NotFound("Account not found.")
        changes = changes_between(account, {"first_name": first, "last_name": last})
        if not changes:
            return account
        is_operator = session.scalar(
            select(PlatformOperator.id).where(PlatformOperator.user_id == user_id).limit(1)
        )
        account.first_name = first
        account.last_name = last
        if is_operator:
            context = PlatformContext(actor_user_id=user_id, correlation_id=correlation_id)
            platform_event(session, context, "user_account.profile_name_updated", account, changes=changes)
        else:
            # A customer account has no organization context here; the account-level
            # convention (as for contact linking) names the user inside the record.
            platform_event(
                session,
                None,
                "user_account.profile_name_updated",
                account,
                changes={**changes, "user_id": user_id},
                correlation_id=correlation_id,
            )
    return account
