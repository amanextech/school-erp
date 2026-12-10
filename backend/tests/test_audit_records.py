"""Audit and security records: what is written, who may read it, and atomicity."""

import logging
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from audit_support import events, writes_failing
from org_support import (
    verify_operator_email,
    Sessions,
    give,
    make_person,
    make_principal,
    make_role,
    make_tenant,
    platform_of,
    run,
    security_operator,
    sql,
    tenant_context,
)
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.audit import denials, repository
from app.authz import service as access_service
from app.authz.context import ScopeType, SupportContext
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, NotFound
from app.organizations import repository as organizations
from app.organizations import service
from app.platform import admin, support
from app.platform.models import SUPPORT

pytestmark = pytest.mark.integration


def _rename(sessions: Sessions, context, school, name: str = "Renamed", version: int = 1):
    return run(
        sessions,
        service.update_school,
        context,
        school.id,
        expected_row_version=version,
        display_name=name,
    )


def _support(sessions: Sessions, tenant, **changes):
    operator = run(
        sessions.kw["info"]["migrator"],
        admin.add_operator,
        login_email=f"s-{uuid.uuid4().hex[:8]}@platform.test",
        role_code=SUPPORT,
    )
    verify_operator_email(sessions, operator.user_id)
    request = {
        "operator_user_id": operator.user_id,
        "reason": "Synthetic ticket",
        "actions": ["school.view", "school.manage"],
        "scope": ScopeType.TENANT,
        "expires_at": datetime.now(UTC) + timedelta(hours=2),
        "correlation_id": str(uuid.uuid4()),
    } | changes
    grant = run(sessions, support.authorize_support, tenant.context, **request)
    return grant, SupportContext(
        actor_user_id=operator.user_id,
        organization_id=tenant.organization.id,
        grant_id=grant.id,
    )


# --- What is recorded ---


def test_a_change_records_actor_subject_scope_time_and_correlation(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    context = replace(tenant.context, correlation_id=str(uuid.uuid4()))
    school = tenant.schools[0]
    before = datetime.now(UTC).replace(tzinfo=None)
    _rename(sessions, context, school)

    (event,) = events(sessions, action_code="school.updated")
    assert event["organization_id"] == tenant.organization.id
    assert (event["school_id"], event["subject_kind"], event["subject_id"]) == (
        school.id,
        "school",
        school.id,
    )
    assert (event["actor_type"], event["actor_id"]) == ("USER", tenant.admin.user_id)
    assert event["support_grant_id"] is None and event["outcome"] == "SUCCESS"
    assert event["correlation_id"] == context.correlation_id
    assert event["changes_json"] == {
        "display_name": {"from": school.display_name, "to": "Renamed"}
    }
    # The database clock, in UTC.
    assert abs(event["occurred_at"] - before) < timedelta(minutes=2)


def test_every_real_service_change_is_recorded(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    person = make_person(sessions, tenant, "p")
    role = make_role(sessions, tenant, "V", ["school.view"])
    held = give(sessions, tenant.context, person, role)
    run(sessions, access_service.revoke_assignment, tenant.context, assignment_id=held.id)
    recorded = {event["action_code"] for event in events(sessions)}
    assert recorded >= {
        "organization.created",
        "school.created",
        "campus.created",
        "membership.created",
        "role.created",
        "role_assignment.created",
        "role_assignment.revoked",
        "organization.first_administrator_invited",
        "invitation.accepted",
    }
    assert {event["organization_id"] for event in events(sessions)} == {tenant.organization.id}
    platform = {e["action_code"] for e in events(sessions, "platform_audit_event")}
    assert platform >= {
        "platform.bootstrapped",
        "organization.created",
        "organization.first_administrator_invited",
    }


def test_no_personal_values_are_stored_in_events(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    make_person(sessions, tenant, "very-private-person")
    run(
        sessions,
        service.update_school,
        tenant.context,
        tenant.schools[0].id,
        expected_row_version=1,
        contact_email="private-contact@school.test",
        contact_phone="+91 99999 12345",
        contact_address="12 Private Lane",
    )
    stored = str(events(sessions)) + str(events(sessions, "platform_audit_event"))
    for secret in ("very-private-person", "private-contact", "99999", "Private Lane", "@org"):
        assert secret not in stored
    (event,) = events(sessions, action_code="school.updated")
    assert event["changes_json"] == {
        "contact_email": "changed",
        "contact_phone": "changed",
        "contact_address": "changed",
    }


def test_repeating_a_request_adds_no_second_record(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    school = tenant.schools[0]
    changed = _rename(sessions, tenant.context, school)
    _rename(sessions, tenant.context, school, version=changed.row_version)  # nothing changes
    with pytest.raises(ConcurrentUpdate):
        _rename(sessions, tenant.context, school, "Other", version=1)  # stale retry
    assert len(events(sessions, action_code="school.updated")) == 1
    run(
        sessions,
        service.set_organization_status,
        platform_of(sessions),
        tenant.organization.id,
        "ACTIVE",
    )
    assert events(sessions, action_code="organization.status_changed") == []


# --- Atomicity ---


def test_a_failed_audit_write_undoes_the_change(
    sessions: Sessions, migrator_engine: Engine
) -> None:
    tenant = make_tenant(sessions, "A")
    school = tenant.schools[0]
    with writes_failing(migrator_engine, "audit_event", "action_code <> 'school.updated'"):
        with pytest.raises(DBAPIError):
            _rename(sessions, tenant.context, school)
    (stored,) = [
        s for s in run(sessions, organizations.list_schools, tenant.context) if s.id == school.id
    ]
    assert (stored.display_name, stored.row_version) == (school.display_name, 1)
    assert events(sessions, action_code="school.updated") == []


@pytest.mark.parametrize("table", ["audit_event", "platform_audit_event", "security_event"])
def test_support_is_not_granted_unless_every_record_is_written(
    sessions: Sessions, migrator_engine: Engine, table: str
) -> None:
    tenant = make_tenant(sessions, "A")
    condition = "action_code <> 'support_grant.authorized'"
    with writes_failing(migrator_engine, table, condition):
        with pytest.raises(DBAPIError):
            _support(sessions, tenant)
    assert sql(sessions, "SELECT id FROM support_access_grant") == []
    assert sql(sessions, "SELECT id FROM delegation_source") == []
    for name in ("audit_event", "platform_audit_event", "security_event"):
        assert events(sessions, name, action_code="support_grant.authorized") == []


def test_a_failed_change_records_no_success(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    with pytest.raises(Conflict):  # duplicate school code
        run(
            sessions,
            service.create_school,
            tenant.context,
            school_code=tenant.schools[0].school_code,
            legal_name="x",
            display_name="x",
        )
    with pytest.raises(InvalidInput):
        _rename(sessions, tenant.context, tenant.schools[0], "  ")
    assert len(events(sessions, action_code="school.created")) == 2
    assert events(sessions, action_code="school.updated") == []


# --- Refusals ---


def test_a_member_refused_is_recorded_for_their_organization(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    context = replace(principal.context, correlation_id=str(uuid.uuid4()))
    with pytest.raises(AccessDenied):
        run(sessions, service.create_campus, context, name="secret plans")
    (event,) = events(sessions, "security_event", outcome="DENIED")
    assert (event["organization_id"], event["actor_id"]) == (
        tenant.organization.id,
        principal.user_id,
    )
    assert (event["action_code"], event["category"], event["reason_code"]) == (
        "campus.create",
        "PERMISSION",
        "NOT_PERMITTED",
    )
    assert event["correlation_id"] == context.correlation_id
    assert "secret plans" not in str(event)
    assert events(sessions, "platform_security_event") == []


def test_an_outsider_cannot_write_into_another_organizations_history(sessions: Sessions) -> None:
    a, b = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    intruder = tenant_context(a.organization.id, b.admin.user_id)
    with pytest.raises(AccessDenied):
        run(sessions, organizations.list_schools, intruder)
    assert events(sessions, "security_event", outcome="DENIED") == []
    (event,) = events(sessions, "platform_security_event")
    assert event["category"] == "CROSS_TENANT"
    assert (event["actor_id"], event["requested_organization_id"]) == (
        b.admin.user_id,
        a.organization.id,
    )


@pytest.mark.parametrize(
    "attempt, category",
    [("self assignment", "PRIVILEGE_ESCALATION"), ("other school", "SCHOOL_SCOPE")],
)
def test_refusals_are_categorised(sessions: Sessions, attempt: str, category: str) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    if attempt == "self assignment":
        role = make_role(sessions, tenant, "V", ["school.view"])
        with pytest.raises(AccessDenied):
            give(sessions, principal.context, principal, role, tenant.schools[0])
    else:
        with pytest.raises(NotFound):
            _rename(sessions, principal.context, tenant.schools[1])
    (event,) = events(sessions, "security_event", outcome="DENIED")
    assert event["category"] == category


def test_recording_a_refusal_commits_nothing_else(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    with sessions() as session:
        session.execute(
            text("UPDATE campus SET name = 'uncommitted' WHERE id = :id"),
            {"id": tenant.campuses[0].id},
        )
        with pytest.raises(AccessDenied):  # refused with the caller's work still pending
            repository.list_audit_events(session, principal.context)
        session.rollback()
    names = [row[0] for row in sql(sessions, "SELECT name FROM campus")]
    assert "uncommitted" not in names
    assert events(sessions, "security_event", action_code="audit_event.list")


def test_a_refusal_stands_when_it_cannot_be_recorded(
    sessions: Sessions, migrator_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    with writes_failing(migrator_engine, "security_event", "outcome <> 'DENIED'"):
        with caplog.at_level(logging.ERROR, "school_erp.security"):
            with pytest.raises(AccessDenied):
                run(sessions, service.create_campus, principal.context, name="x")
    assert "could not be recorded" in caplog.text
    assert events(sessions, "security_event", outcome="DENIED") == []
    assert len(sql(sessions, "SELECT id FROM campus")) == 2


def test_repeated_refusals_are_limited(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    for _ in range(25):
        with pytest.raises(AccessDenied):
            run(sessions, service.create_campus, principal.context, name="x")
    assert len(events(sessions, "security_event", outcome="DENIED")) == denials.LIMITER.per_key
    # A different kind of refusal is still recorded.
    with pytest.raises(AccessDenied):
        run(sessions, access_service.add_member, principal.context, login_email="x@y.test")
    assert events(sessions, "security_event", action_code="membership.create")


def test_the_limiter_reports_what_it_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(denials.time, "monotonic", lambda: clock[0])
    limiter = denials.RateLimiter(window=60, per_key=2, per_actor=3, total=5)
    assert [limiter.admit(1, "a") for _ in range(5)] == [0, 0, None, None, None]
    assert limiter.admit(1, "b") == 0
    assert limiter.admit(1, "c") is None  # per actor
    assert [limiter.admit(2, "a"), limiter.admit(3, "a")] == [0, 0]
    assert limiter.admit(4, "a") is None  # in total
    clock[0] += 61
    assert limiter.admit(1, "a") == 3


def test_successful_changes_are_never_limited(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    school, version = tenant.schools[0], 1
    for number in range(15):
        version = _rename(
            sessions, tenant.context, school, f"Name {number}", version
        ).row_version
    assert len(events(sessions, action_code="school.updated")) == 15


# --- Use of support access ---


def test_support_use_is_recorded_both_for_reads_and_changes(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    grant, context = _support(sessions, tenant)
    run(sessions, organizations.list_schools, context)
    _rename(sessions, context, tenant.schools[0])
    used = events(sessions, actor_type="SUPPORT")
    assert [e["action_code"] for e in used] == ["school.list", "school.updated"]
    assert {(e["support_grant_id"], e["actor_id"]) for e in used} == {
        (grant.id, context.actor_user_id)
    }
    with pytest.raises(AccessDenied):
        run(sessions, organizations.list_campuses, context)
    # A refused support action is visible to the customer and to the platform.
    for table in ("security_event", "platform_security_event"):
        (refused,) = events(sessions, table, outcome="DENIED")
        assert (refused["support_grant_id"], refused["category"]) == (grant.id, "SUPPORT_GRANT")


def test_support_reads_nothing_when_its_use_cannot_be_recorded(
    sessions: Sessions, migrator_engine: Engine
) -> None:
    tenant = make_tenant(sessions, "A")
    _, context = _support(sessions, tenant)
    with writes_failing(migrator_engine, "audit_event", "actor_type <> 'SUPPORT'"):
        with pytest.raises(DBAPIError):
            run(sessions, organizations.list_schools, context)
        with pytest.raises(DBAPIError):
            _rename(sessions, context, tenant.schools[0])
    assert run(sessions, organizations.list_schools, tenant.context)[0].row_version == 1


# --- Who may read ---


def test_each_organization_reads_only_its_own_history(sessions: Sessions) -> None:
    a, b = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    for tenant in (a, b):
        for read in (repository.list_audit_events, repository.list_security_events):
            rows = run(sessions, read, tenant.context)
            assert {row.organization_id for row in rows} <= {tenant.organization.id}
        assert run(sessions, repository.list_audit_events, tenant.context)
    with pytest.raises(AccessDenied):
        run(
            sessions,
            repository.list_audit_events,
            tenant_context(a.organization.id, b.admin.user_id),
        )


def test_a_school_reader_sees_only_that_schools_history(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    reader = make_principal(sessions, tenant, "auditor", 0, permissions=["audit.view"])
    rows = run(sessions, repository.list_audit_events, reader.context)
    assert rows and {row.school_id for row in rows} == {tenant.schools[0].id}


def test_reading_history_needs_the_permission(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    principal = make_principal(sessions, tenant, "principal", 0)
    _, context = _support(sessions, tenant)
    for actor in (principal.context, context, platform_of(sessions)):
        for read in (repository.list_audit_events, repository.list_security_events):
            with pytest.raises(AccessDenied):
                run(sessions, read, actor)
    with pytest.raises(InvalidInput):
        run(sessions, repository.list_audit_events, tenant.context, limit=10_000)


def test_platform_history_is_for_owner_and_security_only(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    _, support_context = _support(sessions, tenant)
    from app.authz.context import PlatformContext

    support_operator = PlatformContext(actor_user_id=support_context.actor_user_id)
    for read in (repository.list_platform_audit_events, repository.list_platform_security_events):
        for allowed in (platform_of(sessions), security_operator(sessions)):
            run(sessions, read, allowed)
        for denied in (tenant.context, support_context, support_operator):
            with pytest.raises(AccessDenied):
                run(sessions, read, denied)


# --- Counterfeit records ---


@pytest.mark.parametrize(
    "columns, errno",
    [
        ({"school_id": "other school"}, 1452),
        ({"actor_type": "SUPPORT"}, 4025),
        ({"actor_type": "SYSTEM"}, 4025),
        ({"outcome": "MAYBE"}, 4025),
    ],
    ids=["another tenant's school", "support without a grant", "system with a user", "outcome"],
)
def test_the_database_refuses_inconsistent_records(
    sessions: Sessions, app_engine: Engine, columns: dict, errno: int
) -> None:
    a, b = make_tenant(sessions, "A"), make_tenant(sessions, "B")
    row = {
        "organization_id": a.organization.id,
        "school_id": None,
        "actor_type": "USER",
        "actor_id": a.admin.user_id,
        "action_code": "forged",
        "subject_kind": "school",
        "subject_id": 1,
        "outcome": "SUCCESS",
        "correlation_id": str(uuid.uuid4()),
    } | columns
    if row["school_id"] == "other school":
        row["school_id"] = b.schools[0].id
    statement = (
        f"INSERT INTO audit_event ({', '.join(row)}) VALUES ({', '.join(':' + n for n in row)})"
    )
    with pytest.raises(DBAPIError) as error:
        with sessionmaker(app_engine, class_=Session)() as session, session.begin():
            session.execute(text(statement), row)
    assert error.value.orig.args[0] == errno, error.value.orig


def test_an_authority_change_on_the_wrong_account_changes_nothing(sessions: Sessions) -> None:
    """A mis-wired or stolen application account cannot change who may do what."""
    tenant = make_tenant(sessions, "A")
    before = len(sql(sessions, "SELECT id FROM user_account"))
    with sessions() as session:  # the ordinary application account
        with pytest.raises(DBAPIError) as error:
            access_service.add_member(session, tenant.context, login_email="x@y.test")
    assert error.value.orig.args[0] == 1142, error.value.orig
    assert len(sql(sessions, "SELECT id FROM user_account")) == before
    assert len(events(sessions, action_code="membership.created")) == 0
