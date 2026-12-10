"""Operator administration and the one-time bootstrap.

These take no context: the authority is possession of the **migration** database
credentials, which the application never has. The application account cannot write
the platform tables at all, so calling these from the application fails in the
database. Run them through ``python -m app.platform.cli``.

Each change writes a platform audit event naming the database account, in the same
transaction.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.audit.events import changes_between, platform_event
from app.authn.models import AuthSession, PasswordCredential
from app.authn.passwords import hash_password, validate_password
from app.authz.models import OrganizationMembership, UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import service_transaction
from app.errors import Conflict, InvalidInput, LastAdministrator, NotFound, ServiceError
from app.organizations.models import ACTIVE, INACTIVE
from app.platform.models import (
    OWNER,
    PLATFORM_ROLES,
    PlatformBootstrap,
    PlatformOperator,
    PlatformRoleAssignment,
)
from app.validation import email_value


def _new_operator(session: Session, login_email: str, role_code: str) -> PlatformOperator:
    # Always a new account: platform identity is never a tenant member's account.
    account = UserAccount(login_email=login_email)
    session.add(account)
    session.flush()
    operator = PlatformOperator(user_id=account.id)
    session.add(operator)
    session.flush()
    session.add(PlatformRoleAssignment(operator_id=operator.id, role_code=role_code))
    return operator


def _role(role_code: str) -> str:
    if role_code not in PLATFORM_ROLES:
        raise InvalidInput(f"role must be one of {sorted(PLATFORM_ROLES)}.")
    return role_code


@guarded("platform.bootstrap", errors=(ServiceError,))
def bootstrap(session: Session, *, login_email: str) -> PlatformOperator:
    """Create the first Platform Owner. Works once for the life of the database."""
    login_email = email_value(login_email)
    with service_transaction(session):
        if session.get(PlatformBootstrap, 1) is not None:
            raise Conflict("The platform is already bootstrapped.")
        if session.scalar(select(func.count()).select_from(PlatformOperator)):
            raise Conflict("The platform already has operators.")
        operator = _new_operator(session, login_email, OWNER)
        session.flush()
        # The single-row primary key also settles two simultaneous attempts.
        session.add(PlatformBootstrap(id=1, operator_id=operator.id))
        platform_event(
            session, None, "platform.bootstrapped", operator, changes={"role_code": OWNER}
        )
    return operator


def _lock_platform(session: Session) -> None:
    if session.scalar(select(PlatformBootstrap.id).with_for_update()) is None:
        raise Conflict("The platform is not bootstrapped.")


@guarded("platform.operator.add", errors=(ServiceError,))
def add_operator(session: Session, *, login_email: str, role_code: str) -> PlatformOperator:
    login_email = email_value(login_email)
    _role(role_code)
    with service_transaction(session):
        _lock_platform(session)
        if session.scalar(
            select(PlatformOperator.id)
            .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
            .where(UserAccount.login_email == login_email)
        ):
            raise Conflict("An operator with this email already exists.")
        operator = _new_operator(session, login_email, role_code)
        platform_event(
            session, None, "platform.operator_added", operator, changes={"role_code": role_code}
        )
    return operator


def _active_owners(session: Session) -> int:
    return session.scalar(
        select(func.count(func.distinct(PlatformOperator.id)))
        .join(PlatformRoleAssignment, PlatformRoleAssignment.operator_id == PlatformOperator.id)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
        .where(
            PlatformOperator.status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            PlatformRoleAssignment.role_code == OWNER,
            PlatformRoleAssignment.status == ACTIVE,
        )
    )


def _operator(session: Session, user_id: int) -> PlatformOperator:
    operator = session.scalar(select(PlatformOperator).where(PlatformOperator.user_id == user_id))
    if operator is None:
        raise NotFound("Operator not found.")
    return operator


def _keep_an_owner(session: Session) -> None:
    session.flush()
    if not _active_owners(session):
        raise LastAdministrator("The platform would be left without an owner.")


def _held_role(session: Session, operator_id: int, role_code: str):
    return session.scalar(
        select(PlatformRoleAssignment).where(
            PlatformRoleAssignment.operator_id == operator_id,
            PlatformRoleAssignment.role_code == role_code,
            PlatformRoleAssignment.status == ACTIVE,
        )
    )


def _revoke_operator_sessions(session: Session, operator: PlatformOperator, reason: str) -> int:
    """Revoke every active session of the operator, inside the caller's transaction.

    OWNER-ACTIVATION-001: deactivation and role revocation end live sessions in the same
    transaction as the authority change, so a session issued under the old authority does
    not outlive it (request-time checks already deny; this removes the session itself).
    """
    now = session.scalar(select(UTC_NOW))
    active = list(
        session.scalars(
            select(AuthSession)
            .where(AuthSession.user_id == operator.user_id, AuthSession.status == ACTIVE)
            .with_for_update()
        )
    )
    for item in active:
        item.status = "REVOKED"
        item.revoked_at = now
        item.revocation_reason = reason
    if active:
        platform_event(
            session,
            None,
            "auth_session.revoked_all",
            active[0],
            changes={"user_id": operator.user_id, "count": len(active), "reason": reason},
        )
    return len(active)


@guarded("platform.operator.set_status", errors=(ServiceError,))
def set_operator_status(session: Session, *, user_id: int, status: str) -> PlatformOperator:
    """Deactivating an operator ends their support access and live sessions at once."""
    if status not in (ACTIVE, INACTIVE):
        raise InvalidInput("status must be ACTIVE or INACTIVE.")
    with service_transaction(session):
        _lock_platform(session)
        operator = _operator(session, user_id)
        changes = changes_between(operator, {"status": status})
        operator.status = status
        _keep_an_owner(session)
        if changes:
            platform_event(
                session, None, "platform.operator_status_changed", operator, changes=changes
            )
        if status == INACTIVE:
            _revoke_operator_sessions(session, operator, "OPERATOR_DEACTIVATED")
    return operator


@guarded("platform.operator.grant_role", errors=(ServiceError,))
def grant_operator_role(session: Session, *, user_id: int, role_code: str) -> PlatformOperator:
    """The only way an existing operator gains a role, emergency authority included."""
    _role(role_code)
    with service_transaction(session):
        _lock_platform(session)
        operator = _operator(session, user_id)
        if _held_role(session, operator.id, role_code) is not None:
            raise Conflict("The operator already holds this role.")
        session.add(PlatformRoleAssignment(operator_id=operator.id, role_code=role_code))
        platform_event(
            session, None, "platform.role_granted", operator, changes={"role_code": role_code}
        )
    return operator


@guarded("platform.operator.revoke_role", errors=(ServiceError,))
def revoke_operator_role(session: Session, *, user_id: int, role_code: str) -> PlatformOperator:
    _role(role_code)
    with service_transaction(session):
        _lock_platform(session)
        operator = _operator(session, user_id)
        held = _held_role(session, operator.id, role_code)
        if held is None:
            raise Conflict("The operator does not hold this role.")
        held.status = "REVOKED"
        _keep_an_owner(session)
        platform_event(
            session, None, "platform.role_revoked", operator, changes={"role_code": role_code}
        )
        _revoke_operator_sessions(session, operator, "PLATFORM_ROLE_REVOKED")
    return operator


@guarded("platform.owner.activate", errors=(ServiceError,))
def activate_owner_credentials(
    session: Session, *, user_id: int, username: str, password: str
) -> PlatformOperator:
    """Set the one-time sign-in credentials of a bootstrapped Platform Owner.

    OWNER-ACTIVATION-001. Works only for an existing operator that is ACTIVE, holds an
    ACTIVE ``PLATFORM_OWNER`` role, has an ACTIVE account, holds no tenant membership and
    has **no password credential yet**; it never creates an account and never touches the
    email verification state. The owner must still verify the login email through the
    normal contact flow before any platform authority applies
    (``app.platform.service.operator_identity_pending``). The password is checked against
    the normal policy and stored only as an Argon2id hash. All checks and writes happen in
    one transaction: a refusal leaves nothing behind.
    """
    from app.authn.accounts import normalize_username

    clean_username = normalize_username(username)
    validate_password(password, username=clean_username)
    password_hash = hash_password(password)
    with service_transaction(session):
        _lock_platform(session)
        operator = _operator(session, user_id)
        if operator.status != ACTIVE:
            raise Conflict("The operator is not active.")
        if _held_role(session, operator.id, OWNER) is None:
            raise Conflict("Only a Platform Owner can be activated with this command.")
        account = session.scalar(
            select(UserAccount).where(UserAccount.id == operator.user_id).with_for_update()
        )
        if account is None or account.account_status != ACTIVE:
            raise Conflict("The owner account is not active.")
        validate_password(password, username=clean_username, email=account.login_email)
        if session.scalar(
            select(OrganizationMembership.id)
            .where(OrganizationMembership.user_id == account.id)
            .limit(1)
        ):
            raise Conflict("A platform operator cannot hold tenant memberships.")
        if session.scalar(
            select(PasswordCredential.id).where(PasswordCredential.user_id == account.id)
        ):
            raise Conflict("The owner already has sign-in credentials.")
        if account.username is not None and account.username != clean_username:
            raise Conflict("The owner already has a different username.")
        if account.username is None:
            if session.scalar(
                select(UserAccount.id).where(UserAccount.username == clean_username)
            ):
                raise Conflict("This username is already taken.")
            account.username = clean_username
        now = session.scalar(select(UTC_NOW))
        session.add(
            PasswordCredential(
                user_id=account.id,
                password_hash=password_hash,
                algorithm="argon2id",
                password_updated_at=now,
            )
        )
        session.flush()
        platform_event(
            session,
            None,
            "platform.owner_credentials_set",
            operator,
            changes={"user_id": account.id, "username_set": True, "email_verified": False},
        )
    return operator
