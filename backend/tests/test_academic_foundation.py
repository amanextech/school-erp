"""Focused disposable MariaDB integration tests for SCHOOL-FOUNDATION-004."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from app.academics.models import AcademicClass, AcademicDepartment, AcademicLevel, AcademicSection, AcademicStream
from app.audit.models import AuditEvent
from app.authz.permissions import DEFAULT_PRINCIPAL_PERMISSIONS
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_sch010_board_templates_cloning_and_school_independence(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "AcademicOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    p1 = sup.make_person(sessions, tenant, "p1")
    p2 = sup.make_person(sessions, tenant, "p2")
    role = sup.make_role(sessions, tenant, "principal", tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    sup.give(sessions, tenant.context, p1, role, s1)
    sup.give(sessions, tenant.context, p2, role, s2)

    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, p1.user_id, "p1-sess"))
    c2 = _client_for(sessions)
    c2.cookies.set("school_erp_session", _bind_and_issue(sessions, p2.user_id, "p2-sess"))

    boards_resp = c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards")
    assert boards_resp.status_code == 200
    boards = {b["board_code"]: b for b in boards_resp.json()["items"]}
    assert {"CBSE", "CISCE", "GSEB"}.issubset(boards)
    cbse_tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    gseb_tv_id = boards["GSEB"]["templates"][0]["latest_version_id"]

    # School 1 applies CBSE starter template
    cfg1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={
            "template_version_id": cbse_tv_id,
            "config_code": "AY2026",
            "name": "CBSE Structure 2026",
            "effective_from": "2026-04-01",
        },
    )
    assert cfg1.status_code == 201
    cfg1_id = cfg1.json()["id"]

    # School 2 applies GSEB starter template independently
    cfg2 = c2.post(
        f"/api/v1/organizations/{org_id}/schools/{s2.id}/academic-configs/from-template",
        json={
            "template_version_id": gseb_tv_id,
            "config_code": "AY2026",
            "name": "GSEB Structure 2026",
            "effective_from": "2026-06-01",
        },
    )
    assert cfg2.status_code == 201

    # School 1 renames Class 10 -> Grade 10; School 2 and template remain untouched
    detail1 = c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg1_id}").json()
    cls10 = next(c for c in detail1["classes"] if c["class_code"] == "CLS_10")
    upd = c1.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg1_id}/classes/{cls10['id']}",
        json={"expected_row_version": cls10["row_version"], "name": "Grade 10"},
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Grade 10"

    # Cross-school read/write is refused
    assert c1.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/academic-configs").status_code == 403
    assert (
        c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg2.json()['id']}").status_code
        == 404
    )

    # Audit event recorded for template application
    with sessions() as db:
        ev = db.scalar(
            select(AuditEvent).where(
                AuditEvent.organization_id == org_id,
                AuditEvent.school_id == s1.id,
                AuditEvent.action_code == "academic.config.apply_template",
            )
        )
        assert ev is not None


def test_sch011_years_terms_calendars_and_timezone(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "CalOrg")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    p1 = sup.make_person(sessions, tenant, "p1")
    role = sup.make_role(sessions, tenant, "principal", tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    sup.give(sessions, tenant.context, p1, role, s1)

    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, p1.user_id, "cal-sess"))

    # Set School timezone override
    tz_patch = c1.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}",
        json={"expected_row_version": s1.row_version, "timezone": "America/New_York"},
    )
    assert tz_patch.status_code == 200

    # Invalid dates refused
    bad_yr = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={
            "year_code": "BAD",
            "name": "Bad Year",
            "starts_on": "2027-03-31",
            "ends_on": "2026-06-01",
        },
    )
    assert bad_yr.status_code == 422

    yr = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={
            "year_code": "2026-27",
            "name": "Academic Year 2026-27",
            "starts_on": "2026-06-01",
            "ends_on": "2027-03-31",
            "calendar_settings_json": {"week_start": "MONDAY"},
        },
    )
    assert yr.status_code == 201
    yr_data = yr.json()
    assert yr_data["effective_timezone"] == "America/New_York"
    assert yr_data["timezone_inherited"] is False
    yr_id = yr_data["id"]

    # Term outside year is refused
    bad_term = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr_id}/terms",
        json={
            "term_code": "T1",
            "name": "Term 1",
            "starts_on": "2026-05-01",
            "ends_on": "2026-10-31",
        },
    )
    assert bad_term.status_code == 422

    t1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr_id}/terms",
        json={
            "term_code": "T1",
            "name": "Term 1",
            "starts_on": "2026-06-01",
            "ends_on": "2026-10-31",
            "display_order": 1,
        },
    )
    assert t1.status_code == 201
    t1_id = t1.json()["id"]

    # Calendar entry inside term
    ev = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr_id}/calendar-entries",
        json={
            "title": "Independence Day",
            "entry_type": "HOLIDAY",
            "starts_on": "2026-08-15",
            "ends_on": "2026-08-15",
            "academic_term_id": t1_id,
        },
    )
    assert ev.status_code == 201

    # Lifecycle: activating without an active config is refused (AC-02)
    act_no_cfg = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr_id}/lifecycle",
        json={"expected_row_version": yr_data["row_version"], "action": "ACTIVATE"},
    )
    assert act_no_cfg.status_code == 409

    # Bind an ACTIVE config covering [2026-06-01, 2027-03-31] and activate
    cfg = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={"config_code": "CAL_CFG", "name": "Cal Config", "effective_from": "2026-06-01"},
    ).json()
    c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/activate",
        json={"expected_row_version": cfg["row_version"]},
    )
    yr_bound = c1.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr_id}",
        json={"expected_row_version": yr_data["row_version"], "academic_config_id": cfg["id"]},
    ).json()

    # Lifecycle: DRAFT -> ACTIVE -> CLOSED; closed year refuses new terms
    act = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr_id}/lifecycle",
        json={"expected_row_version": yr_bound["row_version"], "action": "ACTIVATE"},
    )
    assert act.status_code == 200
    cls = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr_id}/lifecycle",
        json={"expected_row_version": act.json()["row_version"], "action": "CLOSE"},
    )
    assert cls.status_code == 200 and cls.json()["status"] == "CLOSED"
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr_id}/terms",
            json={"term_code": "T2", "name": "Term 2", "starts_on": "2026-11-01", "ends_on": "2027-03-31"},
        ).status_code
        == 409
    )


def test_sch012_sch017_sch018_hierarchy_history_and_workspace_isolation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "HierOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    # Single user managing BOTH s1 and s2 via separate workspace contexts
    multi = sup.make_person(sessions, tenant, "multi")
    role = sup.make_role(sessions, tenant, "principal", tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    sup.give(sessions, tenant.context, multi, role, s1)
    sup.give(sessions, tenant.context, multi, role, s2)

    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, multi.user_id, "multi-acad"))

    # Ambiguous request without X-Workspace-Context fails
    assert client.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs").status_code == 403

    tok1 = client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    ).json()["context_token"]
    tok2 = client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s2.id},
    ).json()["context_token"]
    h1 = {"X-Workspace-Context": tok1}
    h2 = {"X-Workspace-Context": tok2}

    # S1 context cannot access S2 academic configs
    assert client.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/academic-configs", headers=h1).status_code == 403

    # Create department, config v1, levels, class, stream, section in S1
    dept = client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-departments",
        json={"department_code": "SCI", "name": "Science Dept"},
        headers=h1,
    )
    assert dept.status_code == 201
    dept_id = dept.json()["id"]

    cfg_v1 = client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={"config_code": "MAIN", "name": "2025-26 Config", "effective_from": "2025-04-01", "effective_to": "2026-04-01"},
        headers=h1,
    )
    assert cfg_v1.status_code == 201
    v1_id = cfg_v1.json()["id"]

    lv1 = client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v1_id}/levels",
        json={"level_code": "SEC", "name": "Secondary"},
        headers=h1,
    ).json()
    lv2 = client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v1_id}/levels",
        json={"level_code": "SUB", "name": "Sub-Secondary", "parent_level_id": lv1["id"]},
        headers=h1,
    ).json()
    # Circular level hierarchy refused
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v1_id}/levels/{lv1['id']}",
            json={"expected_row_version": lv1["row_version"], "parent_level_id": lv2["id"]},
            headers=h1,
        ).status_code
        == 422
    )

    cls10 = client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v1_id}/classes",
        json={"class_code": "C10", "name": "Class 10", "level_id": lv1["id"], "department_id": dept_id, "allows_streams": False},
        headers=h1,
    ).json()
    # Stream refused when class.allows_streams is False
    st_sci = client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v1_id}/streams",
        json={"stream_code": "SCI", "name": "Science", "department_id": dept_id},
        headers=h1,
    ).json()
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v1_id}/sections",
            json={"class_id": cls10["id"], "section_code": "A", "name": "Section A", "stream_id": st_sci["id"]},
            headers=h1,
        ).status_code
        == 422
    )
    sec_a = client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v1_id}/sections",
        json={"class_id": cls10["id"], "section_code": "A", "name": "Section A", "capacity": 40},
        headers=h1,
    )
    assert sec_a.status_code == 201

    # Activate v1 and bind to an active academic year -> locks v1 for history
    act_v1 = client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v1_id}/activate",
        json={"expected_row_version": cfg_v1.json()["row_version"]},
        headers=h1,
    ).json()
    yr25 = client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={"year_code": "2025-26", "name": "2025-26", "starts_on": "2025-04-01", "ends_on": "2026-03-31", "academic_config_id": v1_id},
        headers=h1,
    ).json()
    client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr25['id']}/lifecycle",
        json={"expected_row_version": yr25["row_version"], "action": "ACTIVATE"},
        headers=h1,
    )

    # Historical/in-use config refuses structural mutation (e.g. renaming Class 10 in v1)
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v1_id}/classes/{cls10['id']}",
            json={"expected_row_version": cls10["row_version"], "name": "Grade 10"},
            headers=h1,
        ).status_code
        == 409
    )

    # Clone v1 -> v2 for 2026-27 and rename Class 10 -> Grade 10 in v2
    cfg_v2 = client.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={
            "config_code": "MAIN",
            "name": "2026-27 Config",
            "effective_from": "2026-04-01",
            "source_config_id": v1_id,
        },
        headers=h1,
    )
    assert cfg_v2.status_code == 201 and cfg_v2.json()["version_number"] == 2
    v2_id = cfg_v2.json()["id"]
    v2_detail = client.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v2_id}", headers=h1).json()
    v2_cls10 = next(c for c in v2_detail["classes"] if c["class_code"] == "C10")
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{v2_id}/classes/{v2_cls10['id']}",
            json={"expected_row_version": v2_cls10["row_version"], "name": "Grade 10"},
            headers=h1,
        ).json()["name"]
        == "Grade 10"
    )

    # Historical as_of query returns v1 ("Class 10") on 2025-10-01 and v2 ("Grade 10") on 2026-10-01
    hist = client.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs?as_of=2025-10-01",
        headers=h1,
    ).json()["items"]
    assert [c["id"] for c in hist] == [v1_id]
    fut = client.get(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs?as_of=2026-10-01",
        headers=h1,
    ).json()["items"]
    assert [c["id"] for c in fut] == [v2_id]

    # S2 context works cleanly for S2 without seeing S1
    assert client.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/academic-configs", headers=h2).json()["total"] == 0


def test_r1_ac01_to_ac06_integrity_and_lifecycle(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "AcadR1Org")
    org_id = tenant.organization.id
    s1 = tenant.schools[0]

    p1 = sup.make_person(sessions, tenant, "p1")
    role = sup.make_role(sessions, tenant, "principal", tuple(DEFAULT_PRINCIPAL_PERMISSIONS))
    sup.give(sessions, tenant.context, p1, role, s1)

    c1 = _client_for(sessions)
    c1.cookies.set("school_erp_session", _bind_and_issue(sessions, p1.user_id, "r1-sess"))

    # AC-01: Department snapshot preserved on locked config even after rename/deactivation
    dept = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-departments",
        json={"department_code": "SCI", "name": "Science Dept"},
    ).json()
    cfg = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={"config_code": "LINEAGE_A", "name": "v1", "effective_from": "2026-04-01"},
    ).json()
    st = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/streams",
        json={"stream_code": "PCM", "name": "PCM", "department_id": dept["id"]},
    ).json()
    assert st["department_name_snapshot"] == "Science Dept"

    # AC-06: allows_streams=False refused when section references a stream
    cls = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/classes",
        json={"class_code": "C11", "name": "Class 11", "allows_streams": True},
    ).json()
    c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/sections",
        json={"class_id": cls["id"], "section_code": "A", "name": "11-A", "stream_id": st["id"]},
    )
    assert (
        c1.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/classes/{cls['id']}",
            json={"expected_row_version": cls["row_version"], "allows_streams": False},
        ).status_code
        == 409
    )

    # AC-04: Overlapping ACTIVE config in same lineage refused; independent lineage allowed
    act_cfg = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/activate",
        json={"expected_row_version": cfg["row_version"]},
    ).json()
    overlap = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={"config_code": "LINEAGE_A", "name": "v2 overlap", "effective_from": "2026-06-01"},
    ).json()
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{overlap['id']}/activate",
            json={"expected_row_version": overlap["row_version"]},
        ).status_code
        == 409
    )
    indep = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs",
        json={"config_code": "LINEAGE_B", "name": "IB Track", "effective_from": "2026-06-01"},
    ).json()
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{indep['id']}/activate",
            json={"expected_row_version": indep["row_version"]},
        ).status_code
        == 200
    )

    # AC-02 & AC-05: Active year locks config, refuses archiving active year's config, and refuses adding new units
    yr = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years",
        json={
            "year_code": "2026-27",
            "name": "2026-27",
            "starts_on": "2026-06-01",
            "ends_on": "2027-03-31",
            "academic_config_id": cfg["id"],
        },
    ).json()
    c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/lifecycle",
        json={"expected_row_version": yr["row_version"], "action": "ACTIVATE"},
    )
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/archive",
            json={"expected_row_version": act_cfg["row_version"]},
        ).status_code
        == 409
    )
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}/classes",
            json={"class_code": "NEW", "name": "Blocked"},
        ).status_code
        == 409
    )

    # AC-01: Rename & deactivate department -> locked config stream snapshot stays "Science Dept"; new stream refuses inactive dept
    dept_v2 = c1.patch(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-departments/{dept['id']}",
        json={"expected_row_version": dept["row_version"], "name": "STEM Dept", "status": "INACTIVE"},
    )
    assert dept_v2.status_code == 200
    detail = c1.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{cfg['id']}").json()
    assert detail["streams"][0]["department_name_snapshot"] == "Science Dept"
    assert (
        c1.post(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/{overlap['id']}/streams",
            json={"stream_code": "S2", "name": "S2", "department_id": dept["id"]},
        ).status_code
        == 422
    )

    # AC-03: Term/year date moves cannot orphan child calendar entries
    t1 = c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/terms",
        json={"term_code": "T1", "name": "Term 1", "starts_on": "2026-06-01", "ends_on": "2026-10-31"},
    ).json()
    c1.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/calendar-entries",
        json={"title": "Oct Event", "entry_type": "ACADEMIC_EVENT", "starts_on": "2026-10-20", "ends_on": "2026-10-20", "academic_term_id": t1["id"]},
    )
    assert (
        c1.patch(
            f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-years/{yr['id']}/terms/{t1['id']}",
            json={"expected_row_version": t1["row_version"], "ends_on": "2026-10-15"},
        ).status_code
        == 409
    )


def test_r1_ac07_mixed_authority_and_support_boundaries(sessions: Sessions) -> None:
    from app.authz.permissions import SUPPORT_GRANTABLE
    from app.authz.context import ScopeType

    assert "academic.view" in SUPPORT_GRANTABLE
    assert "academic.manage" not in SUPPORT_GRANTABLE
    assert "academic_calendar.manage" not in SUPPORT_GRANTABLE

    tenant = sup.make_tenant(sessions, "MixAcadOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    # Single user with School A + School B + limited Trust admin (organization.manage, school.create)
    user = sup.make_person(sessions, tenant, "mix")
    r_school = sup.make_role(sessions, tenant, "acad-viewer", ("academic.view",))
    r_trust = sup.make_role(sessions, tenant, "trust-admin", ("organization.manage", "school.create"))
    sup.give(sessions, tenant.context, user, r_school, s1)
    sup.give(sessions, tenant.context, user, r_school, s2)
    sup.give(sessions, tenant.context, user, r_trust)

    client = _client_for(sessions)
    client.cookies.set("school_erp_session", _bind_and_issue(sessions, user.user_id, "mix-sess"))

    # Omitting X-Workspace-Context is refused even with TENANT permissions
    assert client.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").status_code == 403

    tok_s1 = client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "SCHOOL", "school_id": s1.id},
    ).json()["context_token"]
    tok_trust = client.post(
        "/api/v1/auth/workspaces/select",
        json={"organization_id": org_id, "scope_type": "TENANT"},
    ).json()["context_token"]

    assert client.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards", headers={"X-Workspace-Context": tok_s1}).status_code == 200
    assert client.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/academic-boards", headers={"X-Workspace-Context": tok_s1}).status_code == 403
    assert client.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards", headers={"X-Workspace-Context": tok_trust}).status_code == 403
