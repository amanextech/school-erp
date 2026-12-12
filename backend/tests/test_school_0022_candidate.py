from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import Connection

SPEC = spec_from_file_location(
    "school_0022_candidate",
    Path(__file__).resolve().parents[1] / "migrations/candidates/0022_school_invitation_permission.py",
)
assert SPEC and SPEC.loader
candidate = module_from_spec(SPEC)
SPEC.loader.exec_module(candidate)


class SQLiteStatements:
    """Statement-level candidate test. SQL dialect substitutions give no MariaDB guarantee."""

    def __init__(self, connection: Connection):
        self.connection = connection

    def execute(self, statement, params=None):
        sql = str(statement).replace(" FOR UPDATE", "").replace("UTC_TIMESTAMP(6)", "'2026-12-12'")
        from sqlalchemy import text

        return self.connection.execute(text(sql), params or {})


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    with engine.begin() as c:
        c.connection.driver_connection.create_function("UUID", 0, lambda: "synthetic")
        schema = (
            "CREATE TABLE organization (id INTEGER PRIMARY KEY)",
            "CREATE TABLE role (id INTEGER PRIMARY KEY, organization_id INTEGER, role_code TEXT, status TEXT, is_system_role INTEGER)",
            "CREATE TABLE school (id INTEGER, organization_id INTEGER, status TEXT)",
            "CREATE TABLE role_assignment (id INTEGER, organization_id INTEGER, role_id INTEGER, school_id INTEGER, scope_type TEXT, status TEXT, starts_at TEXT, ends_at TEXT)",
            "CREATE TABLE user_invitation (id INTEGER, organization_id INTEGER, role_id INTEGER, scope_type TEXT, status TEXT, expires_at TEXT)",
            "CREATE TABLE permission (id INTEGER PRIMARY KEY, code TEXT UNIQUE, resource TEXT, action TEXT, description TEXT)",
            "CREATE TABLE role_permission (id INTEGER PRIMARY KEY, organization_id INTEGER, role_id INTEGER, permission_id INTEGER, grant_status TEXT, row_version INTEGER, UNIQUE(organization_id,role_id,permission_id))",
            "CREATE TABLE audit_event (organization_id INTEGER, actor_type TEXT, action_code TEXT, subject_kind TEXT, subject_id INTEGER, outcome TEXT, changes_json TEXT, correlation_id TEXT)",
        )
        for statement in schema:
            c.exec_driver_sql(statement)
        c.exec_driver_sql("INSERT INTO organization VALUES (1),(2)")
        c.exec_driver_sql(
            "INSERT INTO role VALUES "
            "(11,1,'TENANT_SUPER_ADMIN','ACTIVE',1),(12,1,'SCHOOL_ADMINISTRATOR','ACTIVE',0),"
            "(13,1,'OTHER_SYSTEM_ROLE','ACTIVE',1),(21,2,'SCHOOL_ADMINISTRATOR','ACTIVE',0)"
        )
        c.exec_driver_sql("INSERT INTO school VALUES (17,1,'ACTIVE'),(27,2,'ACTIVE')")
        c.exec_driver_sql(
            "INSERT INTO role_assignment VALUES "
            "(1,1,12,17,'SCHOOL','ACTIVE','2026-12-11',NULL),"
            "(2,2,21,27,'SCHOOL','ACTIVE','2026-12-11',NULL)"
        )
        c.exec_driver_sql("INSERT INTO permission(id, code) VALUES (1,'role.assign')")
        yield c
    engine.dispose()


@pytest.mark.parametrize("previous_state", ["ACTIVE", "REVOKED"])
def test_explicit_targets_retries_and_actual_audit(db, previous_state):
    db.exec_driver_sql("INSERT INTO role_permission VALUES (1,1,12,1,?,7)", (previous_state,))
    compat = SQLiteStatements(db)
    for _ in range(2):
        candidate.apply_catalogue_and_grants(compat, {(1, 12)})
    grants = db.exec_driver_sql(
        "SELECT role_id,code,grant_status,row_version FROM role_permission rp "
        "JOIN permission p ON p.id=rp.permission_id ORDER BY role_id,code"
    ).all()
    assert grants == [
        (11, candidate.INVITE, "ACTIVE", 1),
        (12, candidate.INVITE, "ACTIVE", 1),
        (12, candidate.ASSIGN, previous_state, 7),
    ]
    audits = db.exec_driver_sql(
        "SELECT subject_id,json_extract(changes_json,'$.added[0]') FROM audit_event ORDER BY subject_id"
    ).all()
    assert audits == [(11, candidate.INVITE), (12, candidate.INVITE)]


def test_scheduled_tenant_role_fails_before_any_change(db):
    db.exec_driver_sql(
        "INSERT INTO role_assignment VALUES (3,1,12,NULL,'TENANT','ACTIVE','2026-12-13',NULL)"
    )
    with pytest.raises(RuntimeError, match="not an eligible"):
        candidate.apply_catalogue_and_grants(SQLiteStatements(db), {(1, 12)})
    assert db.exec_driver_sql("SELECT count(*) FROM permission").scalar_one() == 1
    assert db.exec_driver_sql("SELECT count(*) FROM audit_event").scalar_one() == 0


def test_target_confirmation_is_explicit_and_downgrade_is_blocked():
    assert candidate._targets("1:12,2:21") == {(1, 12), (2, 21)}
    assert candidate._targets("none") == set()
    with pytest.raises(RuntimeError, match="Supply approved"):
        candidate._targets("")
    with pytest.raises(RuntimeError, match="forward-only"):
        candidate.downgrade()
