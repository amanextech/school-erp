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
from app.authn.profile import person_name
from app.platform.service import require_platform_role
from app.authz.context import PlatformContext
from app.authz.models import OrganizationMembership, UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import service_transaction
from app.errors import Conflict, InvalidInput, LastAdministrator, NotFound, ServiceError
from app.organizations.models import ACTIVE, INACTIVE
from app.platform.models import (
    LEGAL_EDITOR,
    LEGAL_PUBLISHER,
    OWNER,
    PLATFORM_ROLES,
    PRIVACY,
    SECURITY,
    SUPPORT,
    PlatformBootstrap,
    PlatformOperator,
    PlatformRoleAssignment,
)
from app.validation import email_value, text_value

PLATFORM_ROLE_CATALOGUE: tuple[dict[str, str], ...] = (
    {
        "role_code": OWNER,
        "label": "Platform Owner",
        "description": "Full platform governance, registry, operator administration, and legal authority.",
    },
    {
        "role_code": SUPPORT,
        "label": "Support",
        "description": "Customer-authorized temporary support access within approved grant scope.",
    },
    {
        "role_code": SECURITY,
        "label": "Security",
        "description": "Emergency account suspension, suspension review, recovery oversight, and platform audit logs.",
    },
    {
        "role_code": LEGAL_EDITOR,
        "label": "Legal Editor",
        "description": "Draft and manage legal document versions.",
    },
    {
        "role_code": LEGAL_PUBLISHER,
        "label": "Legal Publisher",
        "description": "Review and publish approved legal document versions.",
    },
    {
        "role_code": PRIVACY,
        "label": "Privacy",
        "description": "Handle platform-account data-rights and grievance requests.",
    },
)


def _names(first_name: str | None, last_name: str | None) -> tuple[str | None, str | None]:
    """Both names validated, or neither given (GROUP-C-PLATFORM-OPERATIONS-001)."""
    if first_name is None and last_name is None:
        return None, None
    return person_name(first_name, "first_name"), person_name(last_name, "last_name")


def _new_operator(
    session: Session,
    login_email: str,
    role_code: str,
    first_name: str | None = None,
    last_name: str | None = None,
) -> PlatformOperator:
    # Always a new account: platform identity is never a tenant member's account.
    account = UserAccount(login_email=login_email, first_name=first_name, last_name=last_name)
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
def bootstrap(
    session: Session,
    *,
    login_email: str,
    first_name: str | None = None,
    last_name: str | None = None,
) -> PlatformOperator:
    """Create the first Platform Owner. Works once for the life of the database."""
    login_email = email_value(login_email)
    first_name, last_name = _names(first_name, last_name)
    with service_transaction(session):
        if session.get(PlatformBootstrap, 1) is not None:
            raise Conflict("The platform is already bootstrapped.")
        if session.scalar(select(func.count()).select_from(PlatformOperator)):
            raise Conflict("The platform already has operators.")
        operator = _new_operator(session, login_email, OWNER, first_name, last_name)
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
def add_operator(
    session: Session,
    *,
    login_email: str,
    role_code: str,
    first_name: str | None = None,
    last_name: str | None = None,
) -> PlatformOperator:
    login_email = email_value(login_email)
    first_name, last_name = _names(first_name, last_name)
    _role(role_code)
    with service_transaction(session):
        _lock_platform(session)
        if session.scalar(
            select(PlatformOperator.id)
            .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
            .where(UserAccount.login_email == login_email)
        ):
            raise Conflict("An operator with this email already exists.")
        operator = _new_operator(session, login_email, role_code, first_name, last_name)
        platform_event(
            session, None, "platform.operator_added", operator, changes={"role_code": role_code}
        )
    return operator


@guarded("platform.operator.set_name", errors=(ServiceError,))
def set_operator_name(
    session: Session, *, user_id: int, first_name: str, last_name: str
) -> PlatformOperator:
    """Correct an operator's first and last name (GROUP-C-PLATFORM-OPERATIONS-001, C1).

    Changes those two columns of that one operator's account and nothing else: no role,
    username, contact, credential or status. Audited with the before and after values.
    """
    first = person_name(first_name, "first_name")
    last = person_name(last_name, "last_name")
    with service_transaction(session):
        _lock_platform(session)
        operator = _operator(session, user_id)
        account = session.scalar(
            select(UserAccount).where(UserAccount.id == operator.user_id).with_for_update()
        )
        changes = changes_between(account, {"first_name": first, "last_name": last})
        if changes:
            account.first_name = first
            account.last_name = last
            platform_event(
                session,
                None,
                "platform.operator_name_set",
                account,
                changes={**changes, "user_id": account.id},
            )
    return operator


def _active_owners(session: Session) -> int:
    """Count effectively authorized Platform Owners (active operator, account, role, verified email).

    Uses a locking read so concurrent deactivation/revocation transactions observe
    committed state rather than a stale REPEATABLE READ snapshot.
    """
    owner_ids = session.scalars(
        select(PlatformOperator.id)
        .join(PlatformRoleAssignment, PlatformRoleAssignment.operator_id == PlatformOperator.id)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
        .where(
            PlatformOperator.status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            UserAccount.verified_email.is_not(None),
            PlatformRoleAssignment.role_code == OWNER,
            PlatformRoleAssignment.status == ACTIVE,
        )
        .with_for_update()
    )
    return len(set(owner_ids))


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
def set_operator_status(
    session: Session,
    *,
    user_id: int,
    status: str,
    reason: str | None = None,
    context: PlatformContext | None = None,
    require_transition: bool = False,
) -> PlatformOperator:
    """Deactivating an operator ends their support access and live sessions at once."""
    if status not in (ACTIVE, INACTIVE):
        raise InvalidInput("status must be ACTIVE or INACTIVE.")
    clean_reason = text_value(reason, "reason", 240) if reason is not None else None
    with service_transaction(session):
        _lock_platform(session)
        if context is not None:
            require_platform_role(session, context, OWNER)
        operator = _operator(session, user_id)
        if require_transition and operator.status == status:
            raise Conflict(f"Operator is already {status.lower()}.")
        if status == ACTIVE:
            account = session.scalar(
                select(UserAccount)
                .where(UserAccount.id == operator.user_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if account is None or account.account_status != ACTIVE:
                raise Conflict("The underlying user account is not active.")
            if session.scalar(
                select(OrganizationMembership.id)
                .where(OrganizationMembership.user_id == operator.user_id)
                .limit(1)
            ):
                raise Conflict("Accounts with institutional memberships cannot be active Platform Operators.")
        changes = changes_between(operator, {"status": status})
        operator.status = status
        _keep_an_owner(session)
        if changes or clean_reason is not None:
            payload = dict(changes)
            if clean_reason is not None:
                payload["reason"] = clean_reason
            platform_event(
                session, context, "platform.operator_status_changed", operator, changes=payload
            )
        if status == INACTIVE:
            _revoke_operator_sessions(session, operator, "OPERATOR_DEACTIVATED")
    return operator


@guarded("platform.operator.grant_role", errors=(ServiceError,))
def grant_operator_role(
    session: Session,
    *,
    user_id: int,
    role_code: str,
    reason: str | None = None,
    context: PlatformContext | None = None,
) -> PlatformOperator:
    """The only way an existing operator gains a role, emergency authority included."""
    _role(role_code)
    clean_reason = text_value(reason, "reason", 240) if reason is not None else None
    with service_transaction(session):
        _lock_platform(session)
        if context is not None:
            require_platform_role(session, context, OWNER)
        operator = _operator(session, user_id)
        if _held_role(session, operator.id, role_code) is not None:
            raise Conflict("The operator already holds this role.")
        session.add(PlatformRoleAssignment(operator_id=operator.id, role_code=role_code))
        payload: dict[str, object] = {"role_code": role_code}
        if clean_reason is not None:
            payload["reason"] = clean_reason
        platform_event(
            session, context, "platform.role_granted", operator, changes=payload
        )
    return operator


@guarded("platform.operator.revoke_role", errors=(ServiceError,))
def revoke_operator_role(
    session: Session,
    *,
    user_id: int,
    role_code: str,
    reason: str | None = None,
    context: PlatformContext | None = None,
) -> PlatformOperator:
    _role(role_code)
    clean_reason = text_value(reason, "reason", 240) if reason is not None else None
    with service_transaction(session):
        _lock_platform(session)
        if context is not None:
            require_platform_role(session, context, OWNER)
        operator = _operator(session, user_id)
        held = _held_role(session, operator.id, role_code)
        if held is None:
            raise Conflict("The operator does not hold this role.")
        held.status = "REVOKED"
        _keep_an_owner(session)
        payload: dict[str, object] = {"role_code": role_code}
        if clean_reason is not None:
            payload["reason"] = clean_reason
        platform_event(
            session, context, "platform.role_revoked", operator, changes=payload
        )
        _revoke_operator_sessions(session, operator, "PLATFORM_ROLE_REVOKED")
    return operator


@guarded("platform.operator.roles.list", errors=(ServiceError,))
def list_operator_roles(
    session: Session, *, user_id: int
) -> tuple[PlatformOperator, list[PlatformRoleAssignment]]:
    """Return the operator and all historical/active PlatformRoleAssignment rows."""
    operator = _operator(session, user_id)
    assignments = list(
        session.scalars(
            select(PlatformRoleAssignment)
            .where(PlatformRoleAssignment.operator_id == operator.id)
            .order_by(PlatformRoleAssignment.id.desc())
        )
    )
    return operator, assignments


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
    return _set_initial_credentials(
        session, user_id=user_id, username=username, password=password, owner_only=True
    )


@guarded("platform.operator.activate", errors=(ServiceError,))
def activate_operator_credentials(
    session: Session, *, user_id: int, username: str, password: str
) -> PlatformOperator:
    """Set the one-time sign-in credentials of any provisioned platform operator.

    PLATFORM-ACCOUNT-001. The same rules as :func:`activate_owner_credentials`, for an
    operator holding **any** ACTIVE platform role (for example a Legal Editor). It grants
    no role, never creates an account, never replaces an existing credential (recovery
    and password change remain the only ways to change one) and never verifies the email:
    platform authority still starts only after the operator verifies the login email in
    the app. An operator with no active role is refused, so this cannot activate an
    identity that has nothing to do.
    """
    return _set_initial_credentials(
        session, user_id=user_id, username=username, password=password, owner_only=False
    )


def _set_initial_credentials(
    session: Session, *, user_id: int, username: str, password: str, owner_only: bool
) -> PlatformOperator:
    from app.authn.accounts import normalize_username

    clean_username = normalize_username(username)
    validate_password(password, username=clean_username)
    password_hash = hash_password(password)
    with service_transaction(session):
        _lock_platform(session)
        operator = _operator(session, user_id)
        if operator.status != ACTIVE:
            raise Conflict("The operator is not active.")
        roles = sorted(
            session.scalars(
                select(PlatformRoleAssignment.role_code).where(
                    PlatformRoleAssignment.operator_id == operator.id,
                    PlatformRoleAssignment.status == ACTIVE,
                )
            )
        )
        if owner_only and OWNER not in roles:
            raise Conflict("Only a Platform Owner can be activated with this command.")
        if not roles:
            raise Conflict("The operator holds no active platform role.")
        account = session.scalar(
            select(UserAccount).where(UserAccount.id == operator.user_id).with_for_update()
        )
        if account is None or account.account_status != ACTIVE:
            raise Conflict(
                "The owner account is not active." if owner_only else "The operator account is not active."
            )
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
            raise Conflict(
                "The owner already has sign-in credentials."
                if owner_only
                else "The operator already has sign-in credentials."
            )
        if account.username is not None and account.username != clean_username:
            raise Conflict(
                "The owner already has a different username."
                if owner_only
                else "The operator already has a different username."
            )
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
        changes = {"user_id": account.id, "username_set": True, "email_verified": False}
        if owner_only:
            platform_event(session, None, "platform.owner_credentials_set", operator, changes=changes)
        else:
            platform_event(
                session,
                None,
                "platform.operator_credentials_set",
                operator,
                changes={**changes, "role_codes": roles},
            )
    return operator


@guarded("platform.operator.recovery_status", errors=(ServiceError,))
def get_operator_recovery_status(
    session: Session, *, user_id: int, context: PlatformContext
) -> dict:
    """Inspect an operator's self-service recovery eligibility without exposing contacts or secrets."""
    require_platform_role(session, context, OWNER)
    operator = _operator(session, user_id)
    account = session.get(UserAccount, operator.user_id)
    if account is None:
        raise NotFound("User account not found.")
    active_roles = sorted(
        session.scalars(
            select(PlatformRoleAssignment.role_code).where(
                PlatformRoleAssignment.operator_id == operator.id,
                PlatformRoleAssignment.status == ACTIVE,
            )
        )
    )
    has_password = (
        session.scalar(
            select(PasswordCredential.user_id).where(PasswordCredential.user_id == account.id)
        )
        is not None
    )
    active_sessions = int(
        session.scalar(
            select(func.count())
            .select_from(AuthSession)
            .where(AuthSession.user_id == account.id, AuthSession.status == ACTIVE)
        )
        or 0
    )
    has_verified_email = account.email_verified_at is not None
    has_verified_mobile = account.mobile_verified_at is not None
    self_service_eligible = (
        account.account_status == ACTIVE
        and operator.status == ACTIVE
        and (has_verified_email or has_verified_mobile)
    )
    return {
        "user_id": account.id,
        "operator_status": operator.status,
        "account_status": account.account_status,
        "has_verified_email": has_verified_email,
        "has_verified_mobile": has_verified_mobile,
        "has_password_credential": has_password,
        "active_roles": active_roles,
        "active_session_count": active_sessions,
        "self_service_recovery_eligible": self_service_eligible,
        "authority_verified": has_verified_email,
    }


@guarded("platform.operator.recovery_reset", errors=(ServiceError,))
def initiate_operator_recovery_reset(
    session: Session,
    *,
    user_id: int,
    reason: str,
    context: PlatformContext,
) -> dict:
    """Authorized Owner intervention for an eligible operator: revokes active sessions and
    records audited recovery initiation without setting passwords or changing roles."""
    clean_reason = text_value(reason, "reason", 240)
    with service_transaction(session):
        _lock_platform(session)
        require_platform_role(session, context, OWNER)
        operator = _operator(session, user_id)
        account = session.scalar(
            select(UserAccount)
            .where(UserAccount.id == operator.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if account is None or account.account_status != ACTIVE:
            raise Conflict("The underlying user account is not active.")
        if operator.status != ACTIVE:
            raise Conflict("The operator is inactive and cannot undergo recovery reset.")
        if account.email_verified_at is None and account.mobile_verified_at is None:
            raise Conflict("Operator has no verified contact for account recovery.")
        if session.scalar(
            select(OrganizationMembership.id).where(
                OrganizationMembership.user_id == account.id,
                OrganizationMembership.membership_status != "REVOKED",
            )
        ):
            raise Conflict("Operator holds an incompatible tenant membership.")
        revoked_count = _revoke_operator_sessions(session, operator, "OPERATOR_RECOVERY_RESET")
        platform_event(
            session,
            context,
            "platform.operator_recovery_initiated",
            operator,
            changes={
                "user_id": account.id,
                "reason": clean_reason,
                "revoked_sessions": revoked_count,
            },
        )
    return {
        "user_id": account.id,
        "revoked_sessions": revoked_count,
        "self_service_recovery_eligible": True,
    }
