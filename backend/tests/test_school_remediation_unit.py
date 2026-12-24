from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from sqlalchemy import create_engine, func

from app.authn.models import UserInvitation
from app.authn.service import _check_staff_invitation_recipient, _revalidate_invitation_issuer
from app.authz.access import Access, current_school_memberships
from app.authz.clock import Marks
from app.authz.models import UserAccount
from app.errors import AccessDenied, Conflict
from app.organizations.schools import _current_campus_ids


class TestInvitationIssuer:
    def setup_method(self):
        self.created_at = datetime(2026, 12, 12, 8)
        self.invitation = SimpleNamespace(
            organization_id=1, invited_by_membership_id=2, invited_by_user_id=None,
            school_id=17, scope_type="SCHOOL", created_at=self.created_at,
        )
        self.role = SimpleNamespace(id=3, is_system_role=False, role_code="STAFF")
        self.session = Mock()
        self.session.scalar.return_value = SimpleNamespace(user_id=4)
        self.session.execute.return_value.all.return_value = [
            ("school.view", "ACTIVE", self.created_at - timedelta(days=1)),
        ]
        self.access = Access(schools={
            17: frozenset({"role.assign", "school.view", "membership.invite_school"}),
        })

    def test_current_durable_authority_permits_acceptance(self):
        with patch("app.authn.service.durable_access", return_value=self.access):
            _revalidate_invitation_issuer(self.session, self.invitation, self.role)

    def test_inactive_issuer_membership_denies(self):
        self.session.scalar.return_value = None
        with pytest.raises(AccessDenied):
            _revalidate_invitation_issuer(self.session, self.invitation, self.role)

    def test_missing_durable_authority_denies(self):
        with patch("app.authn.service.durable_access", return_value=Access()):
            with pytest.raises(AccessDenied):
                _revalidate_invitation_issuer(self.session, self.invitation, self.role)

    def test_new_active_grant_requires_fresh_invitation(self):
        self.session.execute.return_value.all.return_value.append(
            ("membership.view", "ACTIVE", self.created_at + timedelta(minutes=1)),
        )
        with patch("app.authn.service.durable_access", return_value=self.access):
            with pytest.raises(Conflict, match="role has changed"):
                _revalidate_invitation_issuer(self.session, self.invitation, self.role)

    def test_system_role_requires_trust_scope(self):
        self.role.is_system_role = True
        with patch("app.authn.service.durable_access", return_value=self.access):
            with pytest.raises(Conflict, match="no longer eligible"):
                _revalidate_invitation_issuer(self.session, self.invitation, self.role)


@pytest.fixture
def connection():
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        conn.connection.driver_connection.create_function("utc_date", 0, lambda: "2026-12-12")
        conn.connection.driver_connection.create_function(
            "utc_timestamp", 1, lambda _: "2026-12-12 08:00:00.000000",
        )
        yield conn
    engine.dispose()


def test_current_school_staff_predicate_excludes_expired_future_and_inactive_roles(connection):
    connection.exec_driver_sql("create table role (organization_id int, id int, status text)")
    connection.exec_driver_sql(
        "create table role_assignment (organization_id int, role_id int, membership_id int, "
        "scope_type text, school_id int, status text, starts_at text, ends_at text, "
        "created_at text default '2026-12-10')"  # recorded before any start: all scheduled
    )
    connection.exec_driver_sql("insert into role values (1,1,'ACTIVE'), (1,2,'INACTIVE'), (2,1,'ACTIVE')")
    connection.exec_driver_sql(
        "insert into role_assignment (organization_id, role_id, membership_id, scope_type, "
        "school_id, status, starts_at, ends_at) values "
        "(1,1,10,'SCHOOL',17,'ACTIVE','2026-12-11',NULL), "
        "(1,1,11,'SCHOOL',17,'ACTIVE','2026-12-13',NULL), "
        "(1,1,12,'SCHOOL',17,'ACTIVE','2026-12-11','2026-12-12 08:00:00.000000'), "
        "(1,2,13,'SCHOOL',17,'ACTIVE','2026-12-11',NULL), "
        "(1,1,14,'SCHOOL',18,'ACTIVE','2026-12-11',NULL), "
        "(2,1,15,'SCHOOL',17,'ACTIVE','2026-12-11',NULL)"
    )
    now = datetime(2026, 12, 12, 8)
    marks = Marks(started_through=now, ended_through=now, verified=True)
    assert connection.scalars(current_school_memberships(marks, 1, 17)).all() == [10]


def test_current_campus_predicate_scopes_shared_sites_and_respects_dates(connection):
    connection.exec_driver_sql(
        "create table school_campus_assignment (organization_id int, school_id int, campus_id int, "
        "status text, starts_on text, ends_on text)"
    )
    connection.exec_driver_sql(
        "insert into school_campus_assignment values "
        "(1,17,21,'ACTIVE','2026-12-12',NULL), "
        "(1,17,22,'ACTIVE','2026-12-13',NULL), "
        "(1,17,23,'ACTIVE','2026-12-10','2026-12-12'), "
        "(1,17,24,'CANCELLED','2026-12-10',NULL), "
        "(1,18,21,'ACTIVE','2026-12-10',NULL), "
        "(1,18,25,'ACTIVE','2026-12-10',NULL), "
        "(2,17,26,'ACTIVE','2026-12-10',NULL)"
    )
    assert connection.scalars(_current_campus_ids(1, 17, today=date(2026, 12, 12))).all() == [21]
    assert connection.scalars(_current_campus_ids(1, 18, today=date(2026, 12, 12))).all() == [21, 25]



def _check_recipient(session):
    """An email recipient at School 17, matched the way ``create_invitation`` matches one."""
    address = "synthetic@example.test"
    _check_staff_invitation_recipient(
        session, 1,
        func.lower(UserAccount.login_email) == address,
        func.lower(UserInvitation.invited_email) == address,
        datetime(2026, 12, 12), 17,
    )


@pytest.mark.parametrize("existing,pending", [(42, None), (None, 42)])
def test_school_invitation_conflict_does_not_disclose_other_memberships(existing, pending):
    session = Mock()
    session.scalar.side_effect = [existing, pending]
    with pytest.raises(Conflict, match="An invitation cannot be created for this address"):
        _check_recipient(session)


def test_unaffiliated_email_can_receive_staff_invitation():
    session = Mock()
    session.scalar.side_effect = [None, None]
    _check_recipient(session)
