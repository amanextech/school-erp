"""Focused tests for PLATFORM-BACKEND-002 Batch 2 (F-02, F-03, F-04, F-06)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.authz import service as authz_service
from app.authz.access import NOTHING, resolve
from app.authz.context import ScopeType, SupportContext
from app.errors import Conflict
from app.platform import admin as platform_admin
from app.platform import support as support_service
from app.platform.models import LEGAL_EDITOR, OWNER, SECURITY, SUPPORT
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_security_foundation_001 import _client_as

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def _owner(sessions: Sessions):
    return _client_as(sessions, sessions.kw["info"]["platform_owner"])


def _add_operator(
    sessions: Sessions,
    role: str = SUPPORT,
    *,
    verify_email: bool = False,
    password: str | None = None,
    external_sub: str | None = None,
) -> int:
    migrator = sessions.kw["info"]["migrator"]
    op = sup.run(
        migrator,
        platform_admin.add_operator,
        login_email=f"b2-{uuid4().hex[:8]}@platform.test",
        role_code=role,
    )
    if password is not None:
        sup.run(
            migrator,
            platform_admin.activate_operator_credentials,
            user_id=op.user_id,
            username=f"u_{uuid4().hex[:10]}",
            password=password,
        )
    if external_sub is not None:
        with migrator() as s:
            with s.begin():
                s.execute(
                    text(
                        "INSERT INTO external_identity (user_id, issuer, subject, status, linked_at, row_version)"
                        " VALUES (:u, 'https://idp.test', :sub, 'ACTIVE', UTC_TIMESTAMP(6), 1)"
                    ),
                    {"u": op.user_id, "sub": external_sub},
                )
    if verify_email:
        sup.verify_operator_email(sessions, op.user_id)
    return op.user_id


# --------------------------------------------------------------------------- F-02 & F-03


def test_f02_f03_operator_readiness_roles_and_metrics_consistency(sessions: Sessions) -> None:
    migrator = sessions.kw["info"]["migrator"]
    otp_only = _add_operator(sessions, SUPPORT, verify_email=True)
    pwd_only = _add_operator(sessions, SUPPORT, verify_email=True, password="Strong!Passphrase99")
    ext_only = _add_operator(sessions, SECURITY, verify_email=True, external_sub=f"sub-{uuid4().hex}")
    unverified_no_cred = _add_operator(sessions, LEGAL_EDITOR, verify_email=False)
    unverified_with_pwd = _add_operator(
        sessions, LEGAL_EDITOR, verify_email=False, password="Strong!Passphrase88"
    )
    inactive_op = _add_operator(sessions, SUPPORT, verify_email=True)
    sup.run(migrator, platform_admin.set_operator_status, user_id=inactive_op, status="INACTIVE")

    inactive_acc = _add_operator(sessions, SUPPORT, verify_email=True)
    with sessions() as s:
        acc_ver = s.execute(
            text("SELECT row_version FROM user_account WHERE id = :u"), {"u": inactive_acc}
        ).scalar_one()
    from app.authn import accounts as acct_service

    sup.run(
        sessions,
        acct_service.set_user_account_status,
        user_id=inactive_acc,
        status="INACTIVE",
        expected_row_version=acc_ver,
        reason="Test inactive account",
    )

    roleless = _add_operator(sessions, SUPPORT, verify_email=True)
    sup.run(migrator, platform_admin.revoke_operator_role, user_id=roleless, role_code=SUPPORT)

    owner = _owner(sessions)
    directory = owner.get("/api/v1/platform/operators", params={"limit": 100}).json()
    metrics = owner.get("/api/v1/platform/metrics").json()
    by_id = {item["user_id"]: item for item in directory["items"]}

    assert by_id[otp_only]["activation_state"] == "ACTIVE"
    assert by_id[pwd_only]["activation_state"] == "ACTIVE"
    assert by_id[ext_only]["activation_state"] == "ACTIVE"
    assert by_id[unverified_no_cred]["activation_state"] == "PENDING_CREDENTIALS"
    assert by_id[unverified_with_pwd]["activation_state"] == "PENDING_EMAIL"
    assert by_id[inactive_op]["activation_state"] == "INACTIVE"
    assert by_id[inactive_acc]["activation_state"] == "INACTIVE"
    assert by_id[roleless]["activation_state"] == "NO_ROLES"
    assert by_id[roleless]["roles"] == []

    assert directory["active"] == metrics["active_operators"]
    assert directory["pending"] == metrics["pending_operator_activation"]
    assert (
        directory["active"] + directory["pending"] + directory["inactive"] + directory["no_roles"]
        == directory["total"]
    )


def test_f03_operator_directory_pagination_over_500_records(sessions: Sessions) -> None:
    migrator = sessions.kw["info"]["migrator"]
    with migrator() as s:
        with s.begin():
            for i in range(510):
                uid = s.execute(
                    text(
                        "INSERT INTO user_account (login_email, email_verified_at, account_status, row_version)"
                        " VALUES (:e, UTC_TIMESTAMP(6), 'ACTIVE', 1)"
                    ),
                    {"e": f"bulk-{i}-{uuid4().hex[:6]}@platform.test"},
                ).lastrowid
                op_id = s.execute(
                    text("INSERT INTO platform_operator (user_id, status, row_version) VALUES (:u, 'ACTIVE', 1)"),
                    {"u": uid},
                ).lastrowid
                s.execute(
                    text(
                        "INSERT INTO platform_role_assignment (operator_id, role_code, status, row_version)"
                        " VALUES (:op, 'PLATFORM_SUPPORT', 'ACTIVE', 1)"
                    ),
                    {"op": op_id},
                )

    owner = _owner(sessions)
    seen_ids: list[int] = []
    offset = 0
    reported_total = None
    reported_active = None
    while True:
        res = owner.get("/api/v1/platform/operators", params={"limit": 100, "offset": offset})
        assert res.status_code == 200
        body = res.json()
        if reported_total is None:
            reported_total = body["total"]
            reported_active = body["active"]
        else:
            assert body["total"] == reported_total
            assert body["active"] == reported_active
        if not body["items"]:
            break
        seen_ids.extend(item["user_id"] for item in body["items"])
        offset += 100

    assert reported_total >= 511
    assert len(seen_ids) == reported_total
    assert len(set(seen_ids)) == reported_total

    # Unauthorized non-owner operator is refused.
    support_id = _add_operator(sessions, SUPPORT, verify_email=True)
    assert _client_as(sessions, support_id).get("/api/v1/platform/operators").status_code == 403


# --------------------------------------------------------------------------- F-04


def test_f04_support_grant_states_effective_authorization_and_totals(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Support Overview Org")
    support_a = _add_operator(sessions, SUPPORT, verify_email=True)
    support_b = _add_operator(sessions, SECURITY, verify_email=True)
    now = datetime.now(UTC)

    g_active = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_a,
        reason="Active grant",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        expires_at=now + timedelta(hours=3),
        correlation_id=str(uuid.uuid4()),
    )
    g_scheduled = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_a,
        reason="Future scheduled grant",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        starts_at=now + timedelta(hours=2),
        expires_at=now + timedelta(hours=5),
        correlation_id=str(uuid.uuid4()),
    )
    g_revoked = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_a,
        reason="Revoked grant",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        expires_at=now + timedelta(hours=3),
        correlation_id=str(uuid.uuid4()),
    )
    sup.run(sessions, support_service.revoke_support, tenant.context, grant_id=g_revoked.id)

    g_expired = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_a,
        reason="Expired grant",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        expires_at=now + timedelta(hours=3),
        correlation_id=str(uuid.uuid4()),
    )
    with sessions.kw["info"]["migrator"]() as s:
        with s.begin():
            s.execute(
                text(
                    "UPDATE support_access_grant SET starts_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 4 HOUR),"
                    " expires_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 1 HOUR) WHERE id = :id"
                ),
                {"id": g_expired.id},
            )

    # Grant whose recipient operator becomes inactive -> INEFFECTIVE.
    g_inactive_op = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_b,
        reason="Recipient deactivated",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        expires_at=now + timedelta(hours=3),
        correlation_id=str(uuid.uuid4()),
    )
    sup.run(
        sessions.kw["info"]["migrator"],
        platform_admin.set_operator_status,
        user_id=support_b,
        status="INACTIVE",
    )

    # Grant whose delegation source was withdrawn -> INEFFECTIVE.
    tenant2 = sup.make_tenant(sessions, "Withdrawn Source Org")
    from app.authz import service as authz_svc

    with sessions() as s:
        super_role_id = s.execute(
            text("SELECT id FROM role WHERE organization_id = :o AND is_system_role = 1 LIMIT 1"),
            {"o": tenant2.organization.id},
        ).scalar_one()
    helper_member = sup.run(
        sessions, authz_svc.add_member, tenant2.context, login_email="helper@tenant2.test"
    )
    helper_assign = sup.run(
        sessions,
        authz_svc.assign_role,
        tenant2.context,
        membership_id=helper_member.id,
        role_id=super_role_id,
        scope=ScopeType.TENANT,
    )
    helper_ctx = sup.tenant_context(tenant2.organization.id, helper_member.user_id)
    g_withdrawn = sup.run(
        sessions,
        support_service.authorize_support,
        helper_ctx,
        operator_user_id=support_a,
        reason="Delegation withdrawn",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        expires_at=now + timedelta(hours=3),
        correlation_id=str(uuid.uuid4()),
    )
    sup.run(sessions, authz_svc.revoke_assignment, tenant2.context, assignment_id=helper_assign.id)

    # Confirm actual resolver agrees with INEFFECTIVE classification.
    with sessions() as s:
        assert (
            resolve(
                s,
                SupportContext(
                    actor_user_id=support_a,
                    organization_id=tenant2.organization.id,
                    grant_id=g_withdrawn.id,
                ),
            )
            == NOTHING
        )
        assert (
            resolve(
                s,
                SupportContext(
                    actor_user_id=support_a,
                    organization_id=tenant.organization.id,
                    grant_id=g_active.id,
                ),
            )
            != NOTHING
        )

    owner = _owner(sessions)
    overview = owner.get("/api/v1/platform/support-grants").json()
    by_id = {item["id"]: item for item in overview["items"]}
    assert by_id[g_active.id]["state"] == "ACTIVE"
    assert by_id[g_scheduled.id]["state"] == "SCHEDULED"
    assert by_id[g_revoked.id]["state"] == "REVOKED"
    assert by_id[g_expired.id]["state"] == "EXPIRED"
    assert by_id[g_inactive_op.id]["state"] == "INEFFECTIVE"
    assert by_id[g_withdrawn.id]["state"] == "INEFFECTIVE"
    assert overview["counts"]["ACTIVE"] == 1
    assert overview["counts"]["SCHEDULED"] == 1
    assert overview["counts"]["REVOKED"] == 1
    assert overview["counts"]["EXPIRED"] == 1
    assert overview["counts"]["INEFFECTIVE"] == 2
    assert overview["total"] == 6

    # Non-owner sees only own grants.
    own = _client_as(sessions, support_a).get("/api/v1/platform/support-grants").json()
    assert own["scope"] == "OWN"
    assert own["total"] == 5
    assert g_inactive_op.id not in {item["id"] for item in own["items"]}


def test_f04_support_grant_pagination_over_100_records(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Bulk Support Org")
    support_u = _add_operator(sessions, SUPPORT, verify_email=True)
    now = datetime.now(UTC)
    for i in range(105):
        sup.run(
            sessions,
            support_service.authorize_support,
            tenant.context,
            operator_user_id=support_u,
            reason=f"Bulk grant {i}",
            actions=["organization.view"],
            scope=ScopeType.TENANT,
            expires_at=now + timedelta(hours=3),
            correlation_id=str(uuid.uuid4()),
        )

    owner = _owner(sessions)
    p1 = owner.get("/api/v1/platform/support-grants", params={"limit": 50, "offset": 0}).json()
    p2 = owner.get("/api/v1/platform/support-grants", params={"limit": 50, "offset": 50}).json()
    p3 = owner.get("/api/v1/platform/support-grants", params={"limit": 50, "offset": 100}).json()
    assert p1["total"] == p2["total"] == p3["total"] == 105
    assert p1["counts"]["ACTIVE"] == 105
    all_ids = [i["id"] for i in p1["items"] + p2["items"] + p3["items"]]
    assert len(all_ids) == 105 and len(set(all_ids)) == 105


# --------------------------------------------------------------------------- F-06


def test_f06_support_grant_idempotency_starts_at_timezones_and_concurrency(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "Idemp Support Org")
    support_u = _add_operator(sessions, SUPPORT, verify_email=True)
    now = datetime.now(UTC).replace(microsecond=0)
    explicit_start = now + timedelta(hours=1)
    expires = now + timedelta(hours=4)
    key1 = str(uuid.uuid4())

    first = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_u,
        reason="Idemp check",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        starts_at=explicit_start,
        expires_at=expires,
        correlation_id=key1,
    )
    # Identical replay
    replay = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_u,
        reason="Idemp check",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        starts_at=explicit_start,
        expires_at=expires,
        correlation_id=key1,
    )
    assert replay.id == first.id

    # Equivalent timezone representation (+05:30)
    ist = timezone(timedelta(hours=5, minutes=30))
    tz_replay = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_u,
        reason="Idemp check",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        starts_at=explicit_start.astimezone(ist),
        expires_at=expires.astimezone(ist),
        correlation_id=key1,
    )
    assert tz_replay.id == first.id

    # Changed explicit starts_at -> Conflict (and no grant mutation or extra audit event)
    with pytest.raises(Conflict, match="different support grant"):
        sup.run(
            sessions,
            support_service.authorize_support,
            tenant.context,
            operator_user_id=support_u,
            reason="Idemp check",
            actions=["organization.view"],
            scope=ScopeType.TENANT,
            starts_at=explicit_start + timedelta(minutes=15),
            expires_at=expires,
            correlation_id=key1,
        )
    assert (
        sup.sql(
            sessions,
            "SELECT COUNT(*) FROM platform_audit_event"
            " WHERE action_code = 'support_grant.authorized'"
            " AND JSON_VALUE(changes_json, '$.request_key') = :k",
            k=key1,
        )[0][0]
        == 1
    )

    # Explicit start within 5s of creation followed by omitted replay -> Conflict!
    key_near = str(uuid.uuid4())
    near_start = datetime.now(UTC) + timedelta(seconds=2)
    near_grant = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_u,
        reason="Explicit near creation",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        starts_at=near_start,
        expires_at=expires,
        correlation_id=key_near,
    )
    assert near_grant.starts_at_explicit is True
    with pytest.raises(Conflict, match="different support grant"):
        sup.run(
            sessions,
            support_service.authorize_support,
            tenant.context,
            operator_user_id=support_u,
            reason="Explicit near creation",
            actions=["organization.view"],
            scope=ScopeType.TENANT,
            starts_at=None,
            expires_at=expires,
            correlation_id=key_near,
        )
    assert (
        sup.sql(
            sessions,
            "SELECT COUNT(*) FROM support_access_grant WHERE correlation_id = :k",
            k=key_near,
        )[0][0]
        == 1
    )

    # Explicit start identical to creation time followed by omitted replay -> Conflict!
    key_exact = str(uuid.uuid4())
    exact_start = datetime.now(UTC)
    exact_grant = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_u,
        reason="Explicit exact creation",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        starts_at=exact_start,
        expires_at=expires,
        correlation_id=key_exact,
    )
    assert exact_grant.starts_at_explicit is True
    with pytest.raises(Conflict, match="different support grant"):
        sup.run(
            sessions,
            support_service.authorize_support,
            tenant.context,
            operator_user_id=support_u,
            reason="Explicit exact creation",
            actions=["organization.view"],
            scope=ScopeType.TENANT,
            starts_at=None,
            expires_at=expires,
            correlation_id=key_exact,
        )

    # Omitted starts_at replay succeeds; omitted -> explicit (even with exact stored timestamp) conflicts!
    key2 = str(uuid.uuid4())
    omitted = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_u,
        reason="Omitted start",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        starts_at=None,
        expires_at=expires,
        correlation_id=key2,
    )
    assert omitted.starts_at_explicit is False
    omitted_replay = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_u,
        reason="Omitted start",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        starts_at=None,
        expires_at=expires,
        correlation_id=key2,
    )
    assert omitted_replay.id == omitted.id
    with pytest.raises(Conflict, match="different support grant"):
        sup.run(
            sessions,
            support_service.authorize_support,
            tenant.context,
            operator_user_id=support_u,
            reason="Omitted start",
            actions=["organization.view"],
            scope=ScopeType.TENANT,
            starts_at=omitted.starts_at.replace(tzinfo=UTC),
            expires_at=expires,
            correlation_id=key2,
        )

    # Other material changes (reason, actions) -> Conflict and original grant untouched.
    with pytest.raises(Conflict, match="different support grant"):
        sup.run(
            sessions,
            support_service.authorize_support,
            tenant.context,
            operator_user_id=support_u,
            reason="Changed reason",
            actions=["organization.view"],
            scope=ScopeType.TENANT,
            starts_at=None,
            expires_at=expires,
            correlation_id=key2,
        )
    assert (
        sup.sql(
            sessions,
            "SELECT reason, starts_at_explicit FROM support_access_grant WHERE id = :id",
            id=omitted.id,
        )[0]
        == ("Omitted start", 0)
    )

    # Historical NULL intent: replay is refused conservatively, while access and revocation work.
    key_hist = str(uuid.uuid4())
    hist = sup.run(
        sessions,
        support_service.authorize_support,
        tenant.context,
        operator_user_id=support_u,
        reason="Historical NULL intent",
        actions=["organization.view"],
        scope=ScopeType.TENANT,
        starts_at=None,
        expires_at=expires,
        correlation_id=key_hist,
    )
    with sessions.kw["info"]["migrator"]() as s:
        with s.begin():
            s.execute(
                text("UPDATE support_access_grant SET starts_at_explicit = NULL WHERE id = :id"),
                {"id": hist.id},
            )
    with pytest.raises(Conflict, match="historical support grant"):
        sup.run(
            sessions,
            support_service.authorize_support,
            tenant.context,
            operator_user_id=support_u,
            reason="Historical NULL intent",
            actions=["organization.view"],
            scope=ScopeType.TENANT,
            starts_at=None,
            expires_at=expires,
            correlation_id=key_hist,
        )
    with sessions() as s:
        assert (
            resolve(
                s,
                SupportContext(
                    actor_user_id=support_u,
                    organization_id=tenant.organization.id,
                    grant_id=hist.id,
                ),
            )
            != NOTHING
        )
    revoked_hist = sup.run(sessions, support_service.revoke_support, tenant.context, grant_id=hist.id)
    assert revoked_hist.status == "REVOKED"

    # Concurrent identical requests create exactly 1 grant and 1 audit event.
    key3 = str(uuid.uuid4())
    outcomes = sup.race(
        [
            lambda: sup.run(
                sessions,
                support_service.authorize_support,
                tenant.context,
                operator_user_id=support_u,
                reason="Concurrent idemp",
                actions=["organization.view"],
                scope=ScopeType.TENANT,
                starts_at=explicit_start,
                expires_at=expires,
                correlation_id=key3,
            )
            for _ in range(4)
        ]
    )
    assert "saved" in outcomes
    assert set(outcomes) <= {"saved", "ConcurrentUpdate"}
    assert (
        sup.sql(
            sessions,
            "SELECT COUNT(*) FROM support_access_grant WHERE correlation_id = :k",
            k=key3,
        )[0][0]
        == 1
    )
    assert (
        sup.sql(
            sessions,
            "SELECT COUNT(*) FROM platform_audit_event"
            " WHERE action_code = 'support_grant.authorized'"
            " AND JSON_VALUE(changes_json, '$.request_key') = :k",
            k=key3,
        )[0][0]
        == 1
    )

    # Concurrent conflicting requests with same correlation_id: exactly 1 grant, others Conflict/ConcurrentUpdate.
    key4 = str(uuid.uuid4())
    conflict_outcomes = sup.race(
        [
            lambda offset_m=m: sup.run(
                sessions,
                support_service.authorize_support,
                tenant.context,
                operator_user_id=support_u,
                reason="Concurrent conflict",
                actions=["organization.view"],
                scope=ScopeType.TENANT,
                starts_at=explicit_start + timedelta(minutes=offset_m),
                expires_at=expires,
                correlation_id=key4,
            )
            for m in range(4)
        ]
    )
    assert conflict_outcomes.count("saved") == 1
    assert set(conflict_outcomes) <= {"saved", "Conflict", "ConcurrentUpdate"}
    assert (
        sup.sql(
            sessions,
            "SELECT COUNT(*) FROM support_access_grant WHERE correlation_id = :k",
            k=key4,
        )[0][0]
        == 1
    )
