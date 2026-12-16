"""Integration tests for Campus & School-Campus Assignment HTTP APIs (SCHOOL-FOUNDATION-003)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.audit.models import AuditEvent
from app.organizations.timezones import local_date_for_timezone
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_campus_crud_and_authorization_boundaries(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "CampusOrg")
    other = sup.make_tenant(sessions, "OtherOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]
    c1, c2 = tenant.campuses[0], tenant.campuses[1]
    principal = sup.make_principal(sessions, tenant, "pr-campus", 0)

    # Bind c1 to s1 and c2 to s2 so principal only has association with c1.
    sup.assign(sessions, tenant, 0, 0, "2026-01-01")
    sup.assign(sessions, tenant, 1, 1, "2026-01-01")

    client = _client_for(sessions)
    base = f"/api/v1/organizations/{org_id}/campuses"

    # Unauthenticated
    assert client.get(base).status_code == 401
    assert client.post(base, json={"name": "Unauth"}).status_code == 401

    # Trust admin create, duplicate code, invalid input, list, get, patch
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm"))
    created = client.post(
        base,
        json={"name": "East Wing", "campus_code": "EAST", "address": {"city": "Vadodara"}},
    )
    assert created.status_code == 201, created.text
    east = created.json()
    assert east["organization_id"] == org_id
    assert east["campus_code"] == "EAST"
    assert east["address_json"] == {"city": "Vadodara"}
    assert east["status"] == "ACTIVE"
    assert east["row_version"] == 1

    # Duplicate code -> 409; blank name -> 422; extra field -> 422
    assert client.post(base, json={"name": "Dup", "campus_code": "east"}).status_code == 409
    assert client.post(base, json={"name": "   "}).status_code == 422
    assert client.post(base, json={"name": "X", "organization_id": other.organization.id}).status_code == 422

    # CSRF required on mutation
    raw = _client_for(sessions, auto_csrf=False)
    raw.cookies.set("school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm-nocsrf"))
    assert raw.post(base, json={"name": "NoCSRF"}).status_code == 403

    # List & pagination
    listed = client.get(f"{base}?limit=2&offset=0")
    assert listed.status_code == 200
    assert listed.json()["total"] == 3
    assert len(listed.json()["items"]) == 2

    # Get & Patch with optimistic concurrency
    assert client.get(f"{base}/{east['id']}").status_code == 200
    assert client.get(f"{base}/999999").status_code == 404
    patched = client.patch(
        f"{base}/{east['id']}",
        json={
            "expected_row_version": east["row_version"],
            "name": "East Annex",
            "address": None,
            "status": "INACTIVE",
        },
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "East Annex"
    assert patched.json()["address_json"] is None
    assert patched.json()["status"] == "INACTIVE"
    assert patched.json()["row_version"] == 2

    # Stale row_version -> 409
    assert (
        client.patch(
            f"{base}/{east['id']}",
            json={"expected_row_version": 1, "name": "Stale"},
        ).status_code
        == 409
    )

    # Status filter
    inactive_list = client.get(f"{base}?status=INACTIVE").json()
    assert [item["id"] for item in inactive_list["items"]] == [east["id"]]

    # Principal (school 1 only): read-only for assigned campus c1; denied on c2, create, patch
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, principal.user_id, "pr"))
    pr_list = client.get(base)
    assert pr_list.status_code == 200
    assert [item["id"] for item in pr_list.json()["items"]] == [c1.id]
    assert client.get(f"{base}/{c1.id}").status_code == 200
    assert client.get(f"{base}/{c2.id}").status_code == 404
    assert client.post(base, json={"name": "Denied"}).status_code == 403
    assert (
        client.patch(
            f"{base}/{c1.id}",
            json={"expected_row_version": c1.row_version, "name": "Denied"},
        ).status_code
        == 403
    )

    # Cross-trust & platform operator isolation
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, other.admin.user_id, "other"))
    assert client.get(base).status_code in (403, 404)
    assert client.get(f"{base}/{c1.id}").status_code in (403, 404)
    assert client.post(base, json={"name": "Cross"}).status_code in (403, 404)

    operator = sup.security_operator(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, operator.actor_user_id, "op"))
    assert client.get(base).status_code == 403


def test_assignment_lifecycle_effective_dates_and_shared_campus_isolation(
    sessions: Sessions,
) -> None:
    tenant = sup.make_tenant(sessions, "AssignOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]
    c1, c2 = tenant.campuses[0], tenant.campuses[1]
    principal = sup.make_principal(sessions, tenant, "pr-assign", 0)  # school 1 only

    today = local_date_for_timezone(tenant.organization.timezone)
    past_start = (today - timedelta(days=90)).isoformat()
    past_end = (today - timedelta(days=30)).isoformat()
    curr_start = (today - timedelta(days=10)).isoformat()
    future_start = (today + timedelta(days=30)).isoformat()
    future_end = (today + timedelta(days=90)).isoformat()

    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, tenant.admin.user_id, "adm"))

    s1_assign_url = f"/api/v1/organizations/{org_id}/schools/{s1.id}/campus-assignments"
    s2_assign_url = f"/api/v1/organizations/{org_id}/schools/{s2.id}/campus-assignments"
    org_assign_url = f"/api/v1/organizations/{org_id}/campus-assignments"

    # Historical, current (shared c1), future, and cancelled assignments
    r_hist = client.post(
        s1_assign_url, json={"campus_id": c1.id, "starts_on": past_start, "ends_on": past_end}
    )
    assert r_hist.status_code == 201
    r_curr = client.post(s1_assign_url, json={"campus_id": c1.id, "starts_on": curr_start})
    assert r_curr.status_code == 201
    r_fut = client.post(
        s1_assign_url, json={"campus_id": c2.id, "starts_on": future_start, "ends_on": future_end}
    )
    assert r_fut.status_code == 201
    # Shared campus c1 assigned to s2 as well
    r_s2 = client.post(s2_assign_url, json={"campus_id": c1.id, "starts_on": curr_start})
    assert r_s2.status_code == 201

    # Overlap refused (409), invalid dates refused (422)
    assert (
        client.post(s1_assign_url, json={"campus_id": c1.id, "starts_on": curr_start}).status_code
        == 409
    )
    assert (
        client.post(
            s1_assign_url,
            json={"campus_id": c2.id, "starts_on": future_start, "ends_on": future_start},
        ).status_code
        == 422
    )

    # Timeframe queries
    curr_items = client.get(f"{s1_assign_url}?timeframe=CURRENT").json()["items"]
    assert [i["id"] for i in curr_items] == [r_curr.json()["id"]]

    fut_items = client.get(f"{s1_assign_url}?timeframe=FUTURE").json()["items"]
    assert [i["id"] for i in fut_items] == [r_fut.json()["id"]]

    hist_items = client.get(f"{s1_assign_url}?timeframe=HISTORICAL").json()["items"]
    assert [i["id"] for i in hist_items] == [r_hist.json()["id"]]

    # as_of query on boundary date: ends_on is exclusive, so as_of=past_end is NOT active
    as_of_hist = client.get(f"{s1_assign_url}?as_of={past_start}").json()["items"]
    assert [i["id"] for i in as_of_hist] == [r_hist.json()["id"]]
    as_of_end = client.get(f"{s1_assign_url}?as_of={past_end}").json()["items"]
    assert as_of_end == []

    # School current campuses endpoint reflects current assignment only (c1, not future c2)
    s1_campuses = client.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/campuses").json()
    assert [c["id"] for c in s1_campuses["items"]] == [c1.id]

    # End current assignment with stale version -> 409, then valid version -> 200
    curr_data = r_curr.json()
    end_day = (today + timedelta(days=5)).isoformat()
    assert (
        client.post(
            f"{s1_assign_url}/{curr_data['id']}/end",
            json={"ends_on": end_day, "expected_row_version": 99},
        ).status_code
        == 409
    )
    ended = client.post(
        f"{s1_assign_url}/{curr_data['id']}/end",
        json={"ends_on": end_day, "expected_row_version": curr_data["row_version"]},
    )
    assert ended.status_code == 200
    assert ended.json()["ends_on"] == end_day
    assert ended.json()["status"] == "ACTIVE"

    # Addressing s2's assignment through s1's URL -> 404
    assert (
        client.post(
            f"{s1_assign_url}/{r_s2.json()['id']}/cancel",
            json={"expected_row_version": r_s2.json()["row_version"]},
        ).status_code
        == 404
    )

    # Cancel future assignment (preserves row in history, allows re-use of period)
    fut_data = r_fut.json()
    cancelled = client.post(
        f"{s1_assign_url}/{fut_data['id']}/cancel",
        json={"expected_row_version": fut_data["row_version"]},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    # Second cancel -> 409
    assert (
        client.post(
            f"{s1_assign_url}/{fut_data['id']}/cancel",
            json={"expected_row_version": cancelled.json()["row_version"]},
        ).status_code
        == 409
    )

    # Principal on School 1: cannot mutate assignments, cannot see School 2 even though c1 is shared
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, principal.user_id, "pr"))
    assert (
        client.post(s1_assign_url, json={"campus_id": c2.id, "starts_on": future_start}).status_code
        == 403
    )
    assert (
        client.post(
            f"{s1_assign_url}/{ended.json()['id']}/cancel",
            json={"expected_row_version": ended.json()["row_version"]},
        ).status_code
        == 403
    )
    assert client.get(s2_assign_url).status_code == 403
    assert client.get(f"{org_assign_url}/{r_s2.json()['id']}").status_code == 404
    assert client.get(f"{org_assign_url}/{ended.json()['id']}").status_code == 200
    pr_org_list = client.get(org_assign_url).json()
    assert all(item["school_id"] == s1.id for item in pr_org_list["items"])
    assert client.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}").status_code in (403, 404)

    # Audit trail recorded
    with sessions() as session:
        actions = set(
            session.scalars(
                select(AuditEvent.action_code).where(AuditEvent.organization_id == org_id)
            ).all()
        )
    assert {
        "school_campus_assignment.created",
        "school_campus_assignment.ended",
        "school_campus_assignment.cancelled",
    } <= actions
