"""AUTH-034: assisted recovery for accounts that have no usable contact.

Implements DEC-AUTH-034-ASSISTED-RECOVERY. The user starts on their own device and keeps a
secret there; no administrator ever holds it or sets a password. One authority verifies the
person, a second, independent one approves, and only the device with the secret can then set
the password, once, within a short window.

Authority is the dedicated ``account_recovery.manage`` permission: at Trust scope, or at every
school where the person holds a role. Inviting or managing members is not enough. Cases stay
valid for 24 hours and, once approved, 30 minutes. Only the attestation and a short evidence
reference are stored, never a document or its number.

**Disabled by default**, and it cannot be enabled in staging or production until it has been
independently accepted.
"""

from __future__ import annotations

import hmac
import logging
import os
import secrets
from datetime import timedelta
from functools import wraps

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit.events import platform_event
from app.authn.accounts import normalize_username
from app.authn.account_security import (
    SecurityNotice,
    end_sessions,
    queue_notices,
    require_fresh_reauth,
    supersede_recovery_tokens,
    verified_destinations,
)
from app.authn.config import mobile_otp_enabled
from app.authn.models import AccountRecoveryCase, AuthSession, PasswordCredential
from app.authn.passwords import hash_password, validate_password
from app.authn.phones import normalize_mobile_number
from app.authn.tokens import generate_token, hash_token
from app.authz.access import durable_access, not_suspended
from app.authz.context import AuthContext, PlatformContext, ScopeType
from app.authz.models import OrganizationMembership, Role, RoleAssignment, UserAccount
from app.db.columns import UTC_NOW
from app.db.transaction import authority_operation, service_transaction
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.organizations.models import ACTIVE, Organization
from app.platform.models import OWNER, SECURITY, PlatformOperator
from app.platform.service import require_platform_role
from app.validation import text_value

ENABLED_VAR = "SCHOOL_ERP_ASSISTED_RECOVERY_ENABLED"
PERMISSION = "account_recovery.manage"
logger = logging.getLogger("school_erp.assisted_recovery")
REQUEST_TTL = timedelta(hours=24)
COMPLETION_TTL = timedelta(minutes=30)
MAX_OPEN_CASES = 3
_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_OPEN = ("REQUESTED", "VERIFIED", "APPROVED")


def enabled() -> bool:
    environment = os.environ.get("SCHOOL_ERP_ENV", "").strip().lower()
    if environment in ("staging", "production"):
        return False
    return os.environ.get(ENABLED_VAR, "").strip().lower() == "true"


def _require_enabled() -> None:
    if not enabled():
        raise NotFound("Assisted recovery is not available.")


def _case_number() -> str:
    return "AR-" + "".join(secrets.choice(_ALPHABET) for _ in range(8))


def _memberships(session: Session, user_id: int) -> list[OrganizationMembership]:
    return list(
        session.scalars(
            select(OrganizationMembership).where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.membership_status != "REVOKED",
            )
        )
    )


def _assignments(session: Session, user_id: int) -> list[tuple[RoleAssignment, Role]]:
    return list(
        session.execute(
            select(RoleAssignment, Role)
            .join(OrganizationMembership, OrganizationMembership.id == RoleAssignment.membership_id)
            .join(Role, Role.id == RoleAssignment.role_id)
            .where(
                OrganizationMembership.user_id == user_id,
                OrganizationMembership.membership_status != "REVOKED",
                RoleAssignment.status == ACTIVE,
            )
        )
    )


def _sensitive(session: Session, user_id: int) -> bool:
    """Privileged or multi-institution accounts need a platform approval."""
    return len(_memberships(session, user_id)) > 1 or any(
        role.is_system_role or assignment.scope_type == ScopeType.TENANT.value
        for assignment, role in _assignments(session, user_id)
    )


def _is_operator(session: Session, user_id: int) -> bool:
    return session.scalar(
        select(PlatformOperator.id).where(PlatformOperator.user_id == user_id)
    ) is not None


def _require_same_person(session: Session, actor: int, row, organization_id, membership_id: int) -> None:
    """The person whose identity was checked must be the holder of the case's account.

    Without this, someone could raise a case for a colleague, show their own identity
    document and be approved for the colleague's account.
    """
    named = session.scalar(
        select(OrganizationMembership.user_id).where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.organization_id == organization_id,
        )
    )
    if named != row.user_id:
        raise AccessDenied(
            "That person does not match this recovery case.", reason="RECOVERY_SUBJECT_MISMATCH"
        )


def _access(session: Session, actor_user_id: int, organization_id: int):
    """Durable grants only: temporary and delegated authority never recovers an account."""
    return durable_access(
        session,
        AuthContext(
            actor_user_id=actor_user_id, organization_id=organization_id, scope=ScopeType.TENANT
        ),
    )


def _require_authority(
    session: Session, actor_user_id: int, organization_id: int, subject_user_id: int
) -> None:
    """Held at Trust scope it covers members of the Trust; held for schools, only a person
    whose every role there is inside those schools and who is not privileged."""
    refused = AccessDenied("You cannot act on this recovery case.", reason="RECOVERY_NOT_PERMITTED")
    if actor_user_id == subject_user_id:
        raise refused
    member_of = {
        m.organization_id: m.membership_status for m in _memberships(session, subject_user_id)
    }
    actor = {m.organization_id: m.membership_status for m in _memberships(session, actor_user_id)}
    if member_of.get(organization_id) != ACTIVE or actor.get(organization_id) != ACTIVE:
        raise refused
    access = _access(session, actor_user_id, organization_id)
    if access.allows(PERMISSION):
        return
    schools = [
        a.school_id
        for a, _ in _assignments(session, subject_user_id)
        if a.organization_id == organization_id
    ]
    if (
        _sensitive(session, subject_user_id)
        or not schools
        or any(s is None or not access.allows(PERMISSION, s) for s in schools)
    ):
        raise refused


def _identify(session: Session, raw: str) -> UserAccount | None:
    """An active account by username, mobile number or unverified email, if exactly one."""
    if "@" in raw:
        match = func.lower(UserAccount.login_email) == raw.lower()
    else:
        try:
            number = normalize_mobile_number(raw)
            match = or_(UserAccount.verified_mobile == number, UserAccount.mobile_number == number)
        except InvalidInput:
            match = func.lower(UserAccount.username) == raw.lower()
    found = list(
        session.scalars(
            select(UserAccount)
            .where(match, UserAccount.account_status == ACTIVE, not_suspended(UserAccount.id))
            .limit(2)
            .with_for_update()
        )
    )
    return found[0] if len(found) == 1 else None


@authority_operation
def request_case(session: Session, *, identifier: str) -> dict:
    """Start on the user's device. The answer is the same whether or not a case was stored."""
    _require_enabled()
    raw = (identifier or "").strip()
    number, (secret, digest) = _case_number(), generate_token()
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        account = _identify(session, raw)
        eligible = (
            account is not None
            and account.email_verified_at is None
            and not _is_operator(session, account.id)
            and bool(_memberships(session, account.id))
        )
        if eligible:
            open_cases = session.scalar(
                select(func.count(AccountRecoveryCase.id)).where(
                    AccountRecoveryCase.user_id == account.id,
                    AccountRecoveryCase.status.in_(_OPEN),
                    AccountRecoveryCase.expires_at > now,
                )
            )
            if open_cases < MAX_OPEN_CASES:
                row = AccountRecoveryCase(
                    case_number=number, user_id=account.id, secret_hash=digest,
                    status="REQUESTED", expires_at=now + REQUEST_TTL,
                )
                session.add(row)
                session.flush()
                platform_event(session, None, "account_recovery.requested", row)
    return {"case_number": number, "device_secret": secret, "expires_at": now + REQUEST_TTL}


def _open_case(session: Session, case_number: str, now) -> AccountRecoveryCase:
    row = session.scalar(
        select(AccountRecoveryCase)
        .where(AccountRecoveryCase.case_number == case_number.strip().upper())
        .with_for_update()
    )
    if row is None or row.status not in _OPEN or row.expires_at <= now:
        raise NotFound("Recovery case not found.")
    return row


def _summary(row: AccountRecoveryCase) -> dict:
    return {"case_number": row.case_number, "status": row.status, "expires_at": row.expires_at}


def _event(session: Session, actor: int, action: str, row: AccountRecoveryCase, **changes) -> None:
    platform_event(
        session, PlatformContext(actor_user_id=actor), f"account_recovery.{action}", row,
        organization_id=row.organization_id, changes={"user_id": row.user_id, **changes},
    )


def _record_refusals(function):
    """A refused staff action is recorded after its own transaction has rolled back."""

    @wraps(function)
    def wrapper(session: Session, **kwargs):
        try:
            return function(session, **kwargs)
        except (AccessDenied, Conflict) as error:
            try:
                with service_transaction(session):
                    row = session.scalar(
                        select(AccountRecoveryCase).where(
                            AccountRecoveryCase.case_number
                            == kwargs["case_number"].strip().upper()
                        )
                    )
                    if row is not None:
                        platform_event(
                            session,
                            PlatformContext(actor_user_id=kwargs["auth_session"].user_id),
                            "account_recovery.action_refused",
                            row,
                            changes={
                                "action": function.__name__,
                                "reason": getattr(error, "reason", type(error).__name__),
                            },
                        )
            except Exception as failure:  # noqa: BLE001 - the refusal stands
                logger.error("a recovery refusal was not recorded: %s", type(failure).__name__)
            raise

    return wrapper


@authority_operation
@_record_refusals
def verify_identity(
    session: Session, *, auth_session: AuthSession, organization_id: int, case_number: str,
    identity_method: str, evidence_reference: str, membership_id: int,
) -> dict:
    """First authority: verified the person in front of them and recorded a reference."""
    _require_enabled()
    reference = text_value(evidence_reference, "evidence_reference", 80)
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        require_fresh_reauth(session, auth_session, now=now,
                             message="Fresh reauthentication is required.")
        row = _open_case(session, case_number, now)
        _require_same_person(session, auth_session.user_id, row, organization_id, membership_id)
        _require_authority(session, auth_session.user_id, organization_id, row.user_id)
        if row.status != "REQUESTED":
            raise Conflict("This case has already been verified.")
        row.status = "VERIFIED"
        row.organization_id = organization_id
        row.initiated_by_user_id = auth_session.user_id
        row.identity_method = identity_method
        row.evidence_reference = reference
        _event(session, auth_session.user_id, "identity_verified", row, method=identity_method)
        result = _summary(row)
    return result


def _approve(session: Session, row: AccountRecoveryCase, actor: int, now) -> None:
    if row.status != "VERIFIED":
        raise Conflict("This case is not awaiting approval.")
    if actor in (row.initiated_by_user_id, row.user_id):
        raise AccessDenied("A different person must approve.", reason="SEPARATION_OF_DUTIES")
    row.status = "APPROVED"
    row.approved_by_user_id = actor
    row.approved_at = now
    row.expires_at = now + COMPLETION_TTL
    _event(session, actor, "approved", row)


@authority_operation
@_record_refusals
def approve_case(
    session: Session, *, auth_session: AuthSession, organization_id: int, case_number: str,
    membership_id: int,
) -> dict:
    """Second authority inside the institution. Not enough for privileged accounts."""
    _require_enabled()
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        require_fresh_reauth(session, auth_session, now=now,
                             message="Fresh reauthentication is required.")
        row = _open_case(session, case_number, now)
        if row.organization_id != organization_id:
            raise NotFound("Recovery case not found.")
        _require_same_person(session, auth_session.user_id, row, organization_id, membership_id)
        _require_authority(session, auth_session.user_id, organization_id, row.user_id)
        if _sensitive(session, row.user_id):
            raise AccessDenied("This account needs platform approval.",
                               reason="PLATFORM_APPROVAL_REQUIRED")
        _approve(session, row, auth_session.user_id, now)
        result = _summary(row)
    return result


@authority_operation
@_record_refusals
def approve_case_platform(
    session: Session, *, auth_session: AuthSession, case_number: str, membership_id: int
) -> dict:
    _require_enabled()
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        require_platform_role(
            session, PlatformContext(actor_user_id=auth_session.user_id), OWNER, SECURITY
        )
        require_fresh_reauth(session, auth_session, now=now,
                             message="Fresh reauthentication is required.")
        row = _open_case(session, case_number, now)
        _require_same_person(
            session, auth_session.user_id, row, row.organization_id, membership_id
        )
        _approve(session, row, auth_session.user_id, now)
        result = _summary(row)
    return result


@authority_operation
@_record_refusals
def cancel_case_platform(session: Session, *, auth_session: AuthSession, case_number: str) -> dict:
    """A security operator stops a suspicious case, whichever institution raised it.

    This is also how a case is rejected: its device secret never completes afterwards.
    """
    _require_enabled()
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        require_platform_role(
            session, PlatformContext(actor_user_id=auth_session.user_id), OWNER, SECURITY
        )
        require_fresh_reauth(session, auth_session, now=now,
                             message="Fresh reauthentication is required.")
        row = _open_case(session, case_number, now)
        row.status = "CANCELLED"
        _event(session, auth_session.user_id, "cancelled", row, by="platform")
        result = _summary(row)
    return result


@authority_operation
@_record_refusals
def cancel_case(
    session: Session, *, auth_session: AuthSession, organization_id: int, case_number: str
) -> dict:
    _require_enabled()
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        require_fresh_reauth(session, auth_session, now=now,
                             message="Fresh reauthentication is required.")
        row = _open_case(session, case_number, now)
        _require_authority(session, auth_session.user_id, organization_id, row.user_id)
        row.status = "CANCELLED"
        _event(session, auth_session.user_id, "cancelled", row)
        result = _summary(row)
    return result


def _subject(session: Session, row: AccountRecoveryCase, organization_id: int) -> dict | None:
    """Only what an authority needs to match the person in front of them to the account."""
    found = session.execute(
        select(OrganizationMembership.id, UserAccount.first_name, UserAccount.last_name)
        .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.user_id == row.user_id,
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.membership_status == ACTIVE,
        )
    ).one_or_none()
    if found is None:
        return None
    return _summary(row) | {
        "organization_id": organization_id,
        "membership_id": found[0],
        "first_name": found[1],
        "last_name": found[2],
        "school_ids": sorted(
            {a.school_id for a, _ in _assignments(session, row.user_id)
             if a.organization_id == organization_id and a.school_id is not None}
        ),
        "platform_approval_required": _sensitive(session, row.user_id),
        "identity_method": row.identity_method,
        "evidence_reference": row.evidence_reference,
    }


def _visible(session: Session, actor: int, organization_id: int, row) -> dict | None:
    try:
        _require_authority(session, actor, organization_id, row.user_id)
    except AccessDenied:
        return None
    return _subject(session, row, organization_id)


def _open_query(now):
    return select(AccountRecoveryCase).where(
        AccountRecoveryCase.status.in_(_OPEN), AccountRecoveryCase.expires_at > now
    )


@authority_operation
def list_cases(session: Session, *, auth_session: AuthSession, organization_id: int) -> list[dict]:
    """Open cases of members this person has authority to act on."""
    _require_enabled()
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        access = _access(session, auth_session.user_id, organization_id)
        if not access.allows(PERMISSION) and not access.school_filter(PERMISSION):
            raise AccessDenied("You cannot view recovery cases.", reason="RECOVERY_NOT_PERMITTED")
        members = select(OrganizationMembership.user_id).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.membership_status == ACTIVE,
        )
        rows = session.scalars(
            _open_query(now)
            .where(AccountRecoveryCase.user_id.in_(members))
            .order_by(AccountRecoveryCase.id.desc())
            .limit(100)
        ).all()
        views = [_visible(session, auth_session.user_id, organization_id, row) for row in rows]
    return [view for view in views if view is not None]


@authority_operation
def get_case(
    session: Session, *, auth_session: AuthSession, organization_id: int, case_number: str
) -> dict:
    _require_enabled()
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        row = _open_case(session, case_number, now)
        view = _visible(session, auth_session.user_id, organization_id, row)
    if view is None:
        raise NotFound("Recovery case not found.")
    return view


def _platform_view(session: Session, row: AccountRecoveryCase) -> dict | None:
    view = _subject(session, row, row.organization_id)
    if view is not None:
        view["organization_name"] = session.scalar(
            select(Organization.display_name).where(Organization.id == row.organization_id)
        )
    return view


@authority_operation
def list_cases_platform(session: Session, *, auth_session: AuthSession) -> list[dict]:
    """Verified and approved cases, to approve or cancel; nothing else about institutions."""
    _require_enabled()
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        require_platform_role(
            session, PlatformContext(actor_user_id=auth_session.user_id), OWNER, SECURITY
        )
        rows = session.scalars(
            _open_query(now)
            .where(AccountRecoveryCase.status.in_(("VERIFIED", "APPROVED")))
            .order_by(AccountRecoveryCase.id)
            .limit(100)
        ).all()
        views = [_platform_view(session, row) for row in rows]
    return [view for view in views if view is not None]


@authority_operation
def get_case_platform(session: Session, *, auth_session: AuthSession, case_number: str) -> dict:
    _require_enabled()
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        require_platform_role(
            session, PlatformContext(actor_user_id=auth_session.user_id), OWNER, SECURITY
        )
        row = _open_case(session, case_number, now)
        view = None if row.organization_id is None else _platform_view(session, row)
    if view is None:
        raise NotFound("Recovery case not found.")
    return view


@authority_operation
@authority_operation
def discard_case(session: Session, *, case_number: str, device_secret: str) -> None:
    """The holding device withdraws its own request. Silent when nothing matches."""
    if not enabled():
        return
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        row = session.scalar(
            select(AccountRecoveryCase)
            .where(AccountRecoveryCase.case_number == case_number)
            .with_for_update()
        )
        if (
            row is not None
            and row.status in _OPEN
            and row.expires_at > now
            and hmac.compare_digest(row.secret_hash, hash_token(device_secret))
        ):
            row.status = "CANCELLED"
            platform_event(session, None, "account_recovery.cancelled", row,
                           changes={"by": "device"})


def complete_case(
    session: Session, *, case_number: str, device_secret: str, new_password: str,
    username: str | None = None, notices: list[SecurityNotice] | None = None,
) -> None:
    """Only the device that started the case can finish it. Grants no session."""
    _require_enabled()
    refused = AccessDenied("Invalid or expired recovery case.", reason="INVALID_RECOVERY_CASE")
    done = False
    with service_transaction(session):
        now = session.scalar(select(UTC_NOW))
        row = session.scalar(
            select(AccountRecoveryCase)
            .where(AccountRecoveryCase.case_number == case_number.strip().upper())
            .with_for_update()
        )
        if (
            row is not None
            and row.status == "APPROVED"
            and row.expires_at > now
            and hmac.compare_digest(row.secret_hash, hash_token(device_secret.strip()))
        ):
            account = session.scalar(
                select(UserAccount)
                .where(UserAccount.id == row.user_id, UserAccount.account_status == ACTIVE,
                       not_suspended(UserAccount.id))
                .with_for_update()
            )
            if account is not None and account.email_verified_at is None:
                if account.username is None and username is not None:
                    chosen = normalize_username(username)
                    if session.scalar(
                        select(UserAccount.id).where(UserAccount.username == chosen)
                    ):
                        raise Conflict("Username is already taken.")
                    account.username = chosen
                if account.username is None and account.mobile_verified_at is None:
                    raise InvalidInput("Choose a username to sign in with.")
                validate_password(
                    new_password, username=account.username, first_name=account.first_name,
                    last_name=account.last_name, email=account.login_email,
                    mobile_number=account.mobile_number,
                )
                credential = session.scalar(
                    select(PasswordCredential)
                    .where(PasswordCredential.user_id == account.id)
                    .with_for_update()
                )
                if credential is None:
                    credential = PasswordCredential(user_id=account.id)
                    session.add(credential)
                credential.password_hash = hash_password(new_password)
                credential.algorithm = "argon2id"
                credential.password_updated_at = now
                row.status = "COMPLETED"
                row.completed_at = now
                session.flush()  # so that only the other open cases are cancelled below
                supersede_recovery_tokens(session, user_id=account.id)
                revoked = end_sessions(
                    session, user_id=account.id, reason="PASSWORD_RESET", now=now
                )
                platform_event(
                    session, None, "account_recovery.completed", row,
                    changes={"user_id": account.id, "sessions_revoked": revoked},
                )
                queue_notices(
                    session, account, "PASSWORD_RESET",
                    verified_destinations(account) if mobile_otp_enabled() else [], notices,
                )
                done = True
        elif row is not None:
            platform_event(session, None, "account_recovery.refused", row,
                           changes={"status": row.status})
    if not done:
        raise refused
