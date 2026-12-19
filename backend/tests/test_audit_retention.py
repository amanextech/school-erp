"""The provisional retention policy classifies history and deletes none of it
(M1A-CLOSE-03). Append-only grants are covered in ``test_db_privileges``."""

from datetime import datetime
from pathlib import Path

import pytest
from org_support import Sessions, make_tenant, security_operator, sql, suspend_account
from sqlalchemy import Engine, text

from app.audit import retention
from app.audit.models import AuditEvent
from app.db.base import Base

BACKEND = Path(__file__).resolve().parents[1]
TABLES = {"audit_event", "security_event", "platform_audit_event", "platform_security_event"}


def test_every_event_table_has_a_category_and_timestamp() -> None:
    assert set(retention.CATEGORIES) == TABLES
    assert len(set(retention.CATEGORIES.values())) == len(TABLES)
    for name in TABLES:
        columns = Base.metadata.tables[name].columns
        assert {"occurred_at", "action_code"} <= set(columns.keys()), name
        assert not columns["occurred_at"].nullable


def test_the_policy_is_seven_years_and_provisional() -> None:
    category, policy = retention.classify(AuditEvent.__tablename__, datetime(2026, 12, 8))
    assert (category, policy.version, policy.years) == (
        "TENANT_BUSINESS",
        "PROVISIONAL-2026-12",
        7,
    )
    assert policy.legally_verified is False
    # Earlier records fall under the first version rather than none.
    assert retention.classify("security_event", datetime(2026, 1, 1))[1] == policy
    assert "legal review" in retention.__doc__.lower()


def test_application_code_contains_no_way_to_delete_history() -> None:
    for path in (BACKEND / "app").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        for marker in ("delete(", "DELETE FROM", "TRUNCATE", "CREATE EVENT"):
            assert marker not in source, f"{path.name}: {marker}"


@pytest.mark.integration
def test_the_database_runs_nothing_that_could(migrator_engine: Engine) -> None:
    """No scheduled event, trigger or cascading delete reaches the history."""
    queries = [
        "SELECT COUNT(*) FROM information_schema.events WHERE event_schema = DATABASE()",
        # The only triggers allowed are the clock's and the academic templates' guards (checked below).
        "SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_schema = DATABASE()"
        " AND event_object_table NOT IN"
        " ('authorization_clock', 'academic_template', 'academic_template_version')",
        "SELECT COUNT(*) FROM information_schema.referential_constraints"
        " WHERE constraint_schema = DATABASE() AND delete_rule IN ('CASCADE', 'SET NULL')",
        "SELECT COUNT(*) FROM information_schema.partitions WHERE table_schema = DATABASE()"
        " AND table_name LIKE '%event' AND partition_name IS NOT NULL",
    ]
    with migrator_engine.connect() as connection:
        assert [connection.scalar(text(query)) for query in queries] == [0, 0, 0, 0]
        guards = connection.execute(text(
            "SELECT trigger_name, action_statement FROM information_schema.triggers"
            " WHERE trigger_schema = DATABASE() ORDER BY trigger_name"
        )).all()
    assert [name for name, _ in guards] == [
        "academic_template_guard", "academic_template_version_guard",  # 0040
        "authorization_clock_no_delete", "authorization_clock_no_rewind",
    ]
    for name, body in guards:  # they refuse; they change nothing
        for verb in ("INSERT ", "UPDATE ", "DELETE FROM", "TRUNCATE"):
            assert verb not in body.upper(), name


@pytest.mark.integration
def test_old_records_stay(sessions: Sessions) -> None:
    tenant = make_tenant(sessions, "A")
    suspend_account(
        sessions, security_operator(sessions), tenant.organization.id, tenant.admin.user_id
    )
    for table in TABLES - {"platform_security_event"}:
        sql(sessions, f"UPDATE {table} SET occurred_at = '2010-01-01'")
    counts = {t: sql(sessions, f"SELECT COUNT(*) FROM {t}")[0][0] for t in TABLES}
    make_tenant(sessions, "B")  # ordinary work afterwards
    for table, before in counts.items():
        kept = sql(sessions, f"SELECT COUNT(*) FROM {table}")[0][0]
        assert kept >= before, table
        old = f"SELECT COUNT(*) FROM {table} WHERE occurred_at = '2010-01-01'"
        assert sql(sessions, old)[0][0] == (0 if table == "platform_security_event" else before)
