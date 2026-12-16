"""Focused R2 closure tests for SCH-031 application-level concurrency & retry."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.authz.context import AuthContext, ScopeType
from app.db.transaction import run_with_transient_retry, service_transaction
from app.errors import ConcurrentUpdate, Conflict, TransientConflict
from app.numbering.models import NumberingAllocation
from app.numbering.service import allocate_reference_number
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_r2_numbering_concurrent_init_existing_counter_and_idempotency(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "R2NumOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    u1 = sup.make_person(sessions, tenant, "r2_num")
    role = sup.make_role(sessions, tenant, "r2_num_r", ("numbering.view", "numbering.manage"))
    sup.give(sessions, tenant.context, u1, role, s1)
    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, u1.user_id, "r2-num"))

    sc_id = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes",
        json={
            "scheme_code": "R2_ADM",
            "reference_type": "ADMISSION_NO",
            "prefix": "ADM",
            "padding_width": 4,
            "start_number": 1,
            "format_pattern": "{PREFIX}-{YYYY}-{SEQ}",
            "reset_policy": "CALENDAR_YEAR",
            "effective_from": "2026-01-01",
        },
    ).json()["id"]
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/numbering-schemes/{sc_id}/activate",
            json={"expected_row_version": 1},
        ).status_code
        == 200
    )

    ctx = AuthContext(
        actor_user_id=u1.user_id,
        organization_id=org_id,
        scope=ScopeType.SCHOOL,
        school_ids=frozenset({s1.id}),
    )

    def _alloc(key: str, res_id: int, as_of_date: date = date(2026, 6, 15)) -> tuple[int, str]:
        with sessions() as db:
            row = run_with_transient_retry(
                db,
                lambda: allocate_reference_number(
                    db,
                    ctx,
                    organization_id=org_id,
                    school_id=s1.id,
                    scheme_id=sc_id,
                    idempotency_key=key,
                    resource_kind="ADMISSION_APPLICATION",
                    resource_id=res_id,
                    as_of=as_of_date,
                    authorizing_permission="numbering.manage",
                ),
            )
            return row.id, row.allocated_value

    # 1. Two simultaneous allocations when counter does not yet exist
    with ThreadPoolExecutor(max_workers=2) as pool:
        first_batch = sorted(list(pool.map(lambda i: _alloc(f"init-{i}", i)[1], [1, 2])))
    assert first_batch == ["ADM-2026-0001", "ADM-2026-0002"]

    # 2. Concurrent allocations against existing counter
    with ThreadPoolExecutor(max_workers=2) as pool:
        second_batch = sorted(list(pool.map(lambda i: _alloc(f"exist-{i}", i)[1], [3, 4])))
    assert second_batch == ["ADM-2026-0003", "ADM-2026-0004"]

    # 3. Concurrent requests using the same idempotency key -> same allocation, no counter advance
    with ThreadPoolExecutor(max_workers=2) as pool:
        same_key_results = list(pool.map(lambda _: _alloc("same-idem-key", 5), [1, 2]))
    assert same_key_results[0] == same_key_results[1]
    assert same_key_results[0][1] == "ADM-2026-0005"

    # 4. Idempotency parameter mismatch refusal (never retried)
    with sessions() as db:
        with pytest.raises(Conflict):
            run_with_transient_retry(
                db,
                lambda: allocate_reference_number(
                    db,
                    ctx,
                    organization_id=org_id,
                    school_id=s1.id,
                    scheme_id=sc_id,
                    idempotency_key="same-idem-key",
                    resource_kind="ADMISSION_APPLICATION",
                    resource_id=999,
                    as_of=date(2026, 6, 15),
                    authorizing_permission="numbering.manage",
                ),
            )

    # 5. Simulated transient MariaDB 1020 on attempt 1 -> full rollback + clean retry on attempt 2
    attempts = 0
    with sessions() as db:
        def _op_same_session() -> str:
            nonlocal attempts
            attempts += 1
            row = allocate_reference_number(
                db,
                ctx,
                organization_id=org_id,
                school_id=s1.id,
                scheme_id=sc_id,
                idempotency_key="flaky-key",
                resource_kind="ADMISSION_APPLICATION",
                resource_id=6,
                as_of=date(2026, 6, 15),
                authorizing_permission="numbering.manage",
            )
            if attempts == 1:
                raise OperationalError("stmt", {}, type("Orig", (), {"args": (1020, "Record changed")})())
            return row.allocated_value

        val = run_with_transient_retry(db, _op_same_session)
    assert attempts == 2
    assert val == "ADM-2026-0006"

    # 6. Retry exhaustion raises TransientConflict (ConcurrentUpdate) cleanly; non-retryable 1054 is NOT retried
    with sessions() as db:
        exhaust_calls = 0

        def _always_deadlock() -> None:
            nonlocal exhaust_calls
            exhaust_calls += 1
            raise OperationalError("stmt", {}, type("Orig", (), {"args": (1213, "Deadlock")})())

        with pytest.raises(TransientConflict):
            run_with_transient_retry(db, _always_deadlock, max_attempts=2)
        assert exhaust_calls == 2
        assert isinstance(TransientConflict("x"), ConcurrentUpdate)

        non_retry_calls = 0

        def _non_retryable() -> None:
            nonlocal non_retry_calls
            non_retry_calls += 1
            raise OperationalError("stmt", {}, type("Orig", (), {"args": (1054, "Unknown column")})())

        with pytest.raises(OperationalError):
            run_with_transient_retry(db, _non_retryable, max_attempts=3)
        assert non_retry_calls == 1

    # 7. Verify all 6 allocated values are unique and sequential
    with sessions() as db:
        vals = list(
            db.scalars(
                select(NumberingAllocation.allocated_value)
                .where(NumberingAllocation.scheme_id == sc_id)
                .order_by(NumberingAllocation.sequence_number)
            ).all()
        )
    assert vals == [
        "ADM-2026-0001",
        "ADM-2026-0002",
        "ADM-2026-0003",
        "ADM-2026-0004",
        "ADM-2026-0005",
        "ADM-2026-0006",
    ]
