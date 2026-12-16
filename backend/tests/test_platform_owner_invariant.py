"""Focused tests for F-01: effective Platform Owner invariant across all removal paths."""

from __future__ import annotations

from datetime import timedelta

import pytest
from org_support import (
    Sessions,
    platform_of,
    race,
    run,
    verify_operator_email,
)
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.audit.models import PlatformAuditEvent
from app.authn import accounts as acct_service
from app.authn import service as authn
from app.authn.models import AuthSession
from app.authn.tokens import generate_token
from app.authz.context import PlatformContext
from app.db.columns import UTC_NOW
from app.errors import AccessDenied, LastAdministrator
from app.organizations import service as org_service
from app.platform import admin
from app.platform import service as platform_service
from app.platform.models import OWNER, SUPPORT, PlatformOperator, PlatformRoleAssignment

pytestmark = pytest.mark.integration


@pytest.fixture
def migrator_sessions(migrator_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(migrator_engine, expire_on_commit=False)


def _create_org(sessions: Sessions, user_id: int):
    return run(
        sessions,
        org_service.create_organization,
        PlatformContext(actor_user_id=user_id),
        legal_name="Invariant Trust",
        display_name="Invariant",
        timezone="Asia/Kolkata",
    )


def _issue_session(migrator_sessions: sessionmaker[Session], user_id: int) -> str:
    tok, tok_hash = generate_token()
    with migrator_sessions() as s:
        with s.begin():
            now = s.scalar(select(UTC_NOW))
            s.add(
                AuthSession(
                    user_id=user_id,
                    token_hash=tok_hash,
                    auth_method="PASSWORD",
                    status="ACTIVE",
                    issued_at=now,
                    last_activity_at=now,
                    expires_at=now + timedelta(hours=1),
                )
            )
    return tok


def _active_session_count(sessions: Sessions, user_id: int) -> int:
    with sessions() as s:
        return s.scalar(
            select(func.count())
            .select_from(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.status == "ACTIVE")
        )


def _audit_count(sessions: Sessions, action_code: str) -> int:
    with sessions() as s:
        return s.scalar(
            select(func.count())
            .select_from(PlatformAuditEvent)
            .where(PlatformAuditEvent.action_code == action_code)
        )


def _effective_owner_count(sessions: Sessions) -> int:
    with sessions() as s:
        return admin._active_owners(s)


def _remove_via_path(
    sessions: Sessions,
    migrator_sessions: sessionmaker[Session],
    user_id: int,
    path: str,
) -> None:
    if path == "operator_status":
        run(migrator_sessions, admin.set_operator_status, user_id=user_id, status="INACTIVE")
    elif path == "revoke_role":
        run(migrator_sessions, admin.revoke_operator_role, user_id=user_id, role_code=OWNER)
    elif path == "account_status":
        with sessions() as s:
            acc = acct_service.get_user_account(s, user_id)
        run(
            sessions,
            acct_service.set_user_account_status,
            user_id=user_id,
            status="INACTIVE",
            expected_row_version=acc.row_version,
            reason="Test owner deactivation",
        )
    else:
        raise ValueError(path)


@pytest.mark.parametrize("path", ["operator_status", "revoke_role", "account_status"])
def test_single_effective_owner_cannot_be_removed(
    sessions: Sessions, migrator_sessions: sessionmaker[Session], path: str
) -> None:
    owner_id = platform_of(sessions).actor_user_id
    tok = _issue_session(migrator_sessions, owner_id)
    before_op_events = _audit_count(sessions, "platform.operator_status_changed")
    before_role_events = _audit_count(sessions, "platform.role_revoked")
    before_acc_events = _audit_count(sessions, "user_account.status_changed")

    with pytest.raises(LastAdministrator):
        _remove_via_path(sessions, migrator_sessions, owner_id, path)

    assert _effective_owner_count(sessions) == 1
    assert _active_session_count(sessions, owner_id) == 1
    with sessions() as s:
        assert authn.lookup_valid_session(s, tok) is not None
        platform_service.require_platform_owner(s, PlatformContext(actor_user_id=owner_id))
    assert _audit_count(sessions, "platform.operator_status_changed") == before_op_events
    assert _audit_count(sessions, "platform.role_revoked") == before_role_events
    assert _audit_count(sessions, "user_account.status_changed") == before_acc_events


@pytest.mark.parametrize("path", ["operator_status", "revoke_role", "account_status"])
def test_unverified_owner_does_not_satisfy_last_owner_guard(
    sessions: Sessions, migrator_sessions: sessionmaker[Session], path: str
) -> None:
    owner_id = platform_of(sessions).actor_user_id
    pending = run(
        migrator_sessions,
        admin.add_operator,
        login_email="pending.owner@platform.test",
        role_code=OWNER,
    )
    tok = _issue_session(migrator_sessions, owner_id)

    with sessions() as s:
        assert platform_service.operator_identity_pending(s, pending.user_id) is True

    with pytest.raises(LastAdministrator):
        _remove_via_path(sessions, migrator_sessions, owner_id, path)

    assert _effective_owner_count(sessions) == 1
    assert _active_session_count(sessions, owner_id) == 1
    with sessions() as s:
        assert authn.lookup_valid_session(s, tok) is not None


@pytest.mark.parametrize("path", ["operator_status", "revoke_role", "account_status"])
@pytest.mark.parametrize("inactive_mode", ["operator_inactive", "account_inactive"])
def test_inactive_verified_owner_does_not_satisfy_last_owner_guard(
    sessions: Sessions,
    migrator_sessions: sessionmaker[Session],
    path: str,
    inactive_mode: str,
) -> None:
    owner_id = platform_of(sessions).actor_user_id
    second = run(
        migrator_sessions,
        admin.add_operator,
        login_email="inactive.owner@platform.test",
        role_code=OWNER,
    )
    verify_operator_email(sessions, second.user_id)

    if inactive_mode == "operator_inactive":
        run(migrator_sessions, admin.set_operator_status, user_id=second.user_id, status="INACTIVE")
    else:
        with sessions() as s:
            acc = acct_service.get_user_account(s, second.user_id)
        run(
            sessions,
            acct_service.set_user_account_status,
            user_id=second.user_id,
            status="INACTIVE",
            expected_row_version=acc.row_version,
            reason="Inactive second owner",
        )

    with pytest.raises(LastAdministrator):
        _remove_via_path(sessions, migrator_sessions, owner_id, path)
    assert _effective_owner_count(sessions) == 1


@pytest.mark.parametrize("path", ["operator_status", "revoke_role", "account_status"])
def test_non_owner_operator_does_not_satisfy_last_owner_guard(
    sessions: Sessions, migrator_sessions: sessionmaker[Session], path: str
) -> None:
    owner_id = platform_of(sessions).actor_user_id
    support = run(
        migrator_sessions,
        admin.add_operator,
        login_email="support.only@platform.test",
        role_code=SUPPORT,
    )
    verify_operator_email(sessions, support.user_id)

    with pytest.raises(LastAdministrator):
        _remove_via_path(sessions, migrator_sessions, owner_id, path)
    assert _effective_owner_count(sessions) == 1


@pytest.mark.parametrize("path", ["operator_status", "revoke_role", "account_status"])
def test_two_effective_owners_allow_removal_with_audit_and_session_invalidation(
    sessions: Sessions, migrator_sessions: sessionmaker[Session], path: str
) -> None:
    owner_id = platform_of(sessions).actor_user_id
    second = run(
        migrator_sessions,
        admin.add_operator,
        login_email="second.eff@platform.test",
        role_code=OWNER,
    )
    verify_operator_email(sessions, second.user_id)
    tok = _issue_session(migrator_sessions, owner_id)

    _remove_via_path(sessions, migrator_sessions, owner_id, path)

    assert _effective_owner_count(sessions) == 1
    assert _active_session_count(sessions, owner_id) == 0
    with sessions() as s:
        assert authn.lookup_valid_session(s, tok) is None
        with pytest.raises(AccessDenied):
            platform_service.require_platform_owner(s, PlatformContext(actor_user_id=owner_id))
        platform_service.require_platform_owner(s, PlatformContext(actor_user_id=second.user_id))
    assert _create_org(sessions, second.user_id)

    expected_event = {
        "operator_status": "platform.operator_status_changed",
        "revoke_role": "platform.role_revoked",
        "account_status": "user_account.status_changed",
    }[path]
    assert _audit_count(sessions, expected_event) >= 1


def test_replacement_becoming_ineligible_before_mutation_keeps_invariant(
    sessions: Sessions, migrator_sessions: sessionmaker[Session]
) -> None:
    owner_id = platform_of(sessions).actor_user_id
    second = run(
        migrator_sessions,
        admin.add_operator,
        login_email="second.revoked@platform.test",
        role_code=OWNER,
    )
    verify_operator_email(sessions, second.user_id)
    assert _effective_owner_count(sessions) == 2

    run(migrator_sessions, admin.revoke_operator_role, user_id=second.user_id, role_code=OWNER)
    assert _effective_owner_count(sessions) == 1

    with pytest.raises(LastAdministrator):
        _remove_via_path(sessions, migrator_sessions, owner_id, "account_status")
    assert _effective_owner_count(sessions) == 1


def test_pending_owner_becomes_eligible_after_legitimate_verification(
    sessions: Sessions, migrator_sessions: sessionmaker[Session]
) -> None:
    owner_id = platform_of(sessions).actor_user_id
    pending = run(
        migrator_sessions,
        admin.add_operator,
        login_email="pending.handoff@platform.test",
        role_code=OWNER,
    )

    with pytest.raises(LastAdministrator):
        _remove_via_path(sessions, migrator_sessions, owner_id, "revoke_role")

    verify_operator_email(sessions, pending.user_id)
    assert _effective_owner_count(sessions) == 2

    _remove_via_path(sessions, migrator_sessions, owner_id, "revoke_role")
    assert _effective_owner_count(sessions) == 1
    assert _create_org(sessions, pending.user_id)


@pytest.mark.parametrize(
    "mode",
    ["both_operator_status", "both_revoke_role", "both_account_status", "mixed_account_and_operator"],
)
def test_concurrent_owner_removals_never_leave_zero_effective_owners(
    sessions: Sessions, migrator_sessions: sessionmaker[Session], mode: str
) -> None:
    owner_id = platform_of(sessions).actor_user_id
    second = run(
        migrator_sessions,
        admin.add_operator,
        login_email="concurrent.owner@platform.test",
        role_code=OWNER,
    )
    verify_operator_email(sessions, second.user_id)
    assert _effective_owner_count(sessions) == 2

    with sessions() as s:
        acc1 = acct_service.get_user_account(s, owner_id)
        acc2 = acct_service.get_user_account(s, second.user_id)

    if mode == "both_operator_status":
        tasks = [
            lambda: run(migrator_sessions, admin.set_operator_status, user_id=owner_id, status="INACTIVE"),
            lambda: run(migrator_sessions, admin.set_operator_status, user_id=second.user_id, status="INACTIVE"),
        ]
    elif mode == "both_revoke_role":
        tasks = [
            lambda: run(migrator_sessions, admin.revoke_operator_role, user_id=owner_id, role_code=OWNER),
            lambda: run(migrator_sessions, admin.revoke_operator_role, user_id=second.user_id, role_code=OWNER),
        ]
    elif mode == "both_account_status":
        tasks = [
            lambda: run(
                sessions,
                acct_service.set_user_account_status,
                user_id=owner_id,
                status="INACTIVE",
                expected_row_version=acc1.row_version,
                reason="Concurrent 1",
            ),
            lambda: run(
                sessions,
                acct_service.set_user_account_status,
                user_id=second.user_id,
                status="INACTIVE",
                expected_row_version=acc2.row_version,
                reason="Concurrent 2",
            ),
        ]
    else:
        tasks = [
            lambda: run(
                sessions,
                acct_service.set_user_account_status,
                user_id=owner_id,
                status="INACTIVE",
                expected_row_version=acc1.row_version,
                reason="Concurrent mixed 1",
            ),
            lambda: run(migrator_sessions, admin.set_operator_status, user_id=second.user_id, status="INACTIVE"),
        ]

    outcomes = race(tasks)
    assert outcomes.count("saved") <= 1, outcomes
    assert set(outcomes) <= {"saved", "LastAdministrator", "ConcurrentUpdate", "TransientConflict"}, outcomes
    assert _effective_owner_count(sessions) >= 1
