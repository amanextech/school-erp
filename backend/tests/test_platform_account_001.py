"""PLATFORM-ACCOUNT-001: initial sign-in credentials for any platform operator.

``activate-operator`` gives an operator added with ``add-operator`` (any active role)
the one-time username and password that only the Platform Owner could get before. It
must never verify the email, grant a role, replace a credential or activate an
operator without a role, and the verified-email gate must still hold.
"""

from __future__ import annotations

import io
import sys
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.audit.models import PlatformAuditEvent
from app.authn.models import PasswordCredential
from app.authz.models import UserAccount
from app.errors import Conflict, InvalidInput, NotFound
from app.platform import admin as platform_admin
from app.platform import cli
from app.platform.models import LEGAL_EDITOR, LEGAL_PUBLISHER, SUPPORT
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_foundation_closure_002 import (
    NEW_PASSWORD,
    PASSWORD,
    _account,
    _active_sessions,
    _activate,
    _bootstrapped_owner,
    _client,
    _migrator,
    _outbox,
    _password_login,
    _session_post,
)


def _add(sessions: Sessions, role: str) -> tuple[int, str]:
    email = f"op-{uuid4().hex[:8]}@synthetic.example"
    operator = sup.run(_migrator(sessions), platform_admin.add_operator, login_email=email, role_code=role)
    return operator.user_id, email


def _activate_operator(sessions: Sessions, user_id: int, username: str, password: str = PASSWORD):
    with _migrator(sessions)() as s:
        return platform_admin.activate_operator_credentials(
            s, user_id=user_id, username=username, password=password
        )


def _verify_in_app(client, email: str) -> None:
    """The normal contact verification, through the capture outbox (no SQL)."""
    link = _session_post(client, "/api/v1/auth/contacts/email/link", {"email": email})
    assert link.status_code in (200, 202), link.text
    code = _outbox(client).latest(recipient=email).secret
    verified = _session_post(client, "/api/v1/auth/contacts/email/verify", {"email": email, "otp_code": code})
    assert verified.status_code == 200, verified.text


def _draft(client, label: str):
    return _session_post(
        client,
        "/api/v1/platform/legal/documents/COOKIE_POLICY/versions",
        {"version_label": label, "language": "en", "title": "Cookie Policy", "content": "# Cookies\n\nSynthetic."},
    )


def _username() -> str:
    return f"op.{uuid4().hex[:8]}"


def test_legal_operators_activate_verify_and_stay_separated(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor_id, editor_email = _add(sessions, LEGAL_EDITOR)
    publisher_id, publisher_email = _add(sessions, LEGAL_PUBLISHER)
    editor_name, publisher_name = _username(), _username()
    editor = _client(sessions, monkeypatch)
    # Provisioned but not activated: no way to sign in.
    assert _password_login(editor, "username", editor_name).status_code == 401

    _activate_operator(sessions, editor_id, editor_name)
    with sessions() as s:
        account = s.get(UserAccount, editor_id)
        assert account.username == editor_name
        assert account.email_verified_at is None  # never auto-verified
        assert s.scalar(
            select(PasswordCredential.algorithm).where(PasswordCredential.user_id == editor_id)
        ) == "argon2id"
        event = s.scalar(
            select(PlatformAuditEvent)
            .where(PlatformAuditEvent.action_code == "platform.operator_credentials_set")
            .order_by(PlatformAuditEvent.id.desc())
            .limit(1)
        )
        assert event is not None
        assert PASSWORD not in str(event.changes_json)
        assert event.changes_json["role_codes"] == [LEGAL_EDITOR]
        assert event.changes_json["email_verified"] is False

    # Signed in, but platform authority is withheld until the email is verified.
    assert _password_login(editor, "username", editor_name).status_code == 200
    me = editor.get("/api/v1/auth/me").json()
    assert me["platform_activation_pending"] is True and me["platform_roles"] == []
    label = f"t{uuid4().hex[:8]}"
    pending = _draft(editor, label)
    assert pending.status_code == 403 and pending.json()["code"] == "PLATFORM_ACTIVATION_PENDING"

    _verify_in_app(editor, editor_email)
    me = editor.get("/api/v1/auth/me").json()
    assert me["platform_activation_pending"] is False
    assert me["platform_roles"] == [LEGAL_EDITOR]
    assert me["memberships"] == []
    draft = _draft(editor, label)
    assert draft.status_code == 201, draft.text
    version = draft.json()

    publisher = _client(sessions, monkeypatch)
    _activate_operator(sessions, publisher_id, publisher_name)
    assert _password_login(publisher, "username", publisher_name).status_code == 200
    _verify_in_app(publisher, publisher_email)
    assert publisher.get("/api/v1/auth/me").json()["platform_roles"] == [LEGAL_PUBLISHER]

    # Separation of duties: the editor cannot publish, the publisher cannot draft,
    # and neither holds owner authority.
    publish_path = f"/api/v1/platform/legal/versions/{version['id']}/publish"
    body = {"expected_row_version": version["row_version"]}
    assert _session_post(editor, publish_path, body).status_code == 403
    assert _draft(publisher, f"u{uuid4().hex[:8]}").status_code == 403
    trust = {"legal_name": "Refused Trust", "display_name": "Refused", "timezone": "Asia/Kolkata"}
    assert _session_post(editor, "/api/v1/organizations", trust).status_code == 403
    assert _session_post(publisher, "/api/v1/organizations", trust).status_code == 403
    # Discard the synthetic draft (editor authority) so it never reaches a public read.
    discarded = _session_post(
        editor, f"/api/v1/platform/legal/versions/{version['id']}/discard", body
    )
    assert discarded.status_code == 200, discarded.text

    # Email + password sign-in works only now that the email is verified.
    other = _client(sessions, monkeypatch, capture=False)
    assert _password_login(other, "email", editor_email).status_code == 200


def test_operator_activation_refusals_leave_nothing_behind(sessions: Sessions) -> None:
    editor_id, _ = _add(sessions, LEGAL_EDITOR)
    name = _username()
    with pytest.raises(InvalidInput):
        _activate_operator(sessions, editor_id, name, password="short")
    with pytest.raises(InvalidInput):
        _activate_operator(sessions, editor_id, name, password=f"{name} plus more words")
    with sessions() as s:
        assert s.scalar(select(PasswordCredential.id).where(PasswordCredential.user_id == editor_id)) is None
        assert s.get(UserAccount, editor_id).username is None

    taken = _username()
    _account(sessions, taken)
    with pytest.raises(Conflict):
        _activate_operator(sessions, editor_id, taken)

    # Ordinary accounts are not operators: nothing to activate (no elevation).
    with pytest.raises(NotFound):
        _activate_operator(sessions, _account(sessions, _username()), _username())

    # An inactive operator, and an operator whose every role is revoked, are refused.
    inactive_id, _ = _add(sessions, SUPPORT)
    with _migrator(sessions)() as s:
        platform_admin.set_operator_status(s, user_id=inactive_id, status="INACTIVE")
    with pytest.raises(Conflict):
        _activate_operator(sessions, inactive_id, _username())
    roleless_id, _ = _add(sessions, LEGAL_PUBLISHER)
    with _migrator(sessions)() as s:
        platform_admin.revoke_operator_role(s, user_id=roleless_id, role_code=LEGAL_PUBLISHER)
    with pytest.raises(Conflict):
        _activate_operator(sessions, roleless_id, _username())

    # One time only: no credential replacement through this command, either one.
    _activate_operator(sessions, editor_id, name)
    with sessions() as s:
        stored = s.scalar(select(PasswordCredential.password_hash).where(PasswordCredential.user_id == editor_id))
    with pytest.raises(Conflict):
        _activate_operator(sessions, editor_id, name, password=NEW_PASSWORD)
    with sessions() as s:
        assert s.scalar(
            select(PasswordCredential.password_hash).where(PasswordCredential.user_id == editor_id)
        ) == stored

    # The owner command still refuses non-owners; the operator command grants no role.
    with pytest.raises(Conflict):
        _activate(sessions, roleless_id, username=_username())
    with sessions() as s:
        from app.platform.models import PlatformOperator, PlatformRoleAssignment

        roles = s.scalars(
            select(PlatformRoleAssignment.role_code)
            .join(PlatformOperator, PlatformOperator.id == PlatformRoleAssignment.operator_id)
            .where(PlatformOperator.user_id == editor_id, PlatformRoleAssignment.status == "ACTIVE")
        ).all()
        assert roles == [LEGAL_EDITOR]


def test_owner_can_also_use_operator_activation_and_existing_owner_flow_is_unchanged(
    sessions: Sessions,
) -> None:
    owner = _bootstrapped_owner(sessions)
    _activate_operator(sessions, owner, "platform.owner")
    with pytest.raises(Conflict):  # the owner command now sees an existing credential
        _activate(sessions, owner)
    with sessions() as s:
        assert s.get(UserAccount, owner).email_verified_at is None


def test_role_revocation_ends_an_activated_legal_operator_session(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor_id, editor_email = _add(sessions, LEGAL_EDITOR)
    name = _username()
    _activate_operator(sessions, editor_id, name)
    client = _client(sessions, monkeypatch)
    assert _password_login(client, "username", name).status_code == 200
    _verify_in_app(client, editor_email)
    assert client.get("/api/v1/auth/me").json()["platform_roles"] == [LEGAL_EDITOR]
    with _migrator(sessions)() as s:
        platform_admin.revoke_operator_role(s, user_id=editor_id, role_code=LEGAL_EDITOR)
    assert _active_sessions(sessions, editor_id) == 0
    assert client.get("/api/v1/auth/me").status_code == 401


# --- Command line ---


class _Stdin(io.TextIOWrapper):
    def isatty(self) -> bool:  # pragma: no cover - trivial
        return False


@pytest.fixture
def cli_database(migrator_test_settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "migrator_settings", lambda: migrator_test_settings)


def test_command_line_activate_operator_reads_stdin_and_prints_no_secret(
    cli_database, sessions: Sessions, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    editor_id, editor_email = _add(sessions, LEGAL_EDITOR)
    name = _username()
    monkeypatch.setattr(sys, "stdin", _Stdin(io.BytesIO(f"﻿{PASSWORD}\r\n".encode()), encoding="utf-8"))
    assert cli.main(["activate-operator", "--user-id", str(editor_id), "--username", name, "--password-stdin"]) == 0
    out = capsys.readouterr()
    assert f"operator user id {editor_id}" in out.out
    for secret in (PASSWORD, editor_email, name):
        assert secret not in out.out + out.err
    # Second run: refused, and the refusal reveals no secret either.
    monkeypatch.setattr(sys, "stdin", _Stdin(io.BytesIO(f"{NEW_PASSWORD}\n".encode()), encoding="utf-8"))
    assert cli.main(["activate-operator", "--user-id", str(editor_id), "--username", name, "--password-stdin"]) == 1
    out = capsys.readouterr()
    assert "already has sign-in credentials" in out.err
    assert NEW_PASSWORD not in out.out + out.err
    # Without a terminal and without --password-stdin, the prompt is refused.
    assert cli.main(["activate-operator", "--user-id", str(editor_id), "--username", name]) == 1
