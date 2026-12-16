"""Focused disposable MariaDB integration tests for SCHOOL-FOUNDATION-006."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.audit.models import AuditEvent
from app.authz.models import OrganizationMembership, RoleAssignment
from tests import org_support as sup
from tests.org_support import Sessions
from tests.test_trust_api import _bind_and_issue, _client_for

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]


def test_sch021_regulatory_profile_identifiers_verification_and_isolation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "RegOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    mgr = sup.make_person(sessions, tenant, "reg_mgr")
    ver = sup.make_person(sessions, tenant, "reg_ver")
    m_role = sup.make_role(sessions, tenant, "reg_mgr_role", ("school_regulatory.view", "school_regulatory.manage"))
    v_role = sup.make_role(sessions, tenant, "reg_ver_role", ("school_regulatory.view", "school_regulatory.verify"))
    sup.give(sessions, tenant.context, mgr, m_role, s1)
    sup.give(sessions, tenant.context, ver, v_role, s1)

    cm = _client_for(sessions)
    cm.cookies.set("school_erp_session", _bind_and_issue(sessions, mgr.user_id, "mgr-sess"))
    cv = _client_for(sessions)
    cv.cookies.set("school_erp_session", _bind_and_issue(sessions, ver.user_id, "ver-sess"))

    # Upsert regulatory profile (YEAR_ONLY)
    prof = cm.put(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/regulatory-profile",
        json={
            "establishment_precision": "YEAR_ONLY",
            "establishment_year": 1998,
            "management_classification": "TRUST_MANAGED",
            "school_classification": "SENIOR_SECONDARY",
            "regulatory_authorities": ["CBSE", "STATE_DEPT"],
            "declared_grade_coverage": "Grades 1 to 12",
            "change_reason": "Initial statutory profile",
        },
    )
    assert prof.status_code == 200
    assert prof.json()["verification_status"] == "INSTITUTION_PROVIDED"

    # Optimistic concurrency check on update
    stale = cm.put(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/regulatory-profile",
        json={
            "establishment_precision": "EXACT_DATE",
            "establishment_date": "1998-06-15",
            "change_reason": "Stale attempt",
            "expected_row_version": 99,
        },
    )
    assert stale.status_code == 409

    # Manager without school_regulatory.verify cannot verify
    unauth_ver = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/regulatory-profile/verify",
        json={"expected_row_version": 1, "verification_status": "EXTERNALLY_VERIFIED"},
    )
    assert unauth_ver.status_code == 403

    # Verifier records verification
    ok_ver = cv.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/regulatory-profile/verify",
        json={
            "expected_row_version": 1,
            "verification_status": "EXTERNALLY_VERIFIED",
            "verification_notes": "Checked physical certificate",
        },
    )
    assert ok_ver.status_code == 200
    assert ok_ver.json()["verification_status"] == "EXTERNALLY_VERIFIED"

    # External identifier (UDISE_PLUS) independent of school_code
    udise = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/regulatory-identifiers",
        json={
            "identifier_type": "UDISE_PLUS",
            "identifier_value": "24070100101",
            "issuing_authority": "Ministry of Education",
            "jurisdiction": "IN-GJ",
            "effective_from": "2020-04-01",
            "change_reason": "Initial UDISE+ entry",
        },
    )
    assert udise.status_code == 201
    id_row = udise.json()["id"]

    # Duplicate overlapping active identifier refused
    dup = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/regulatory-identifiers",
        json={
            "identifier_type": "UDISE_PLUS",
            "identifier_value": "24070100101",
            "issuing_authority": "Ministry of Education",
            "effective_from": "2022-04-01",
            "change_reason": "Duplicate overlap",
        },
    )
    assert dup.status_code == 409

    # Cross-School isolation
    assert cm.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/regulatory-profile").status_code == 403

    # Retire identifier
    ret = cm.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/regulatory-identifiers/{id_row}/retire",
        json={"expected_row_version": 1, "change_reason": "Superseded"},
    )
    assert ret.status_code == 200
    assert ret.json()["status"] == "RETIRED"


def test_sch022_affiliations_multiple_renewal_and_template_separation(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "AffilOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    c_super = _client_for(sessions)
    c_super.cookies.set("school_erp_session", _bind_and_issue(sessions, tenant.context.actor_user_id, "super-aff"))

    # Applying a CBSE starter template creates zero official affiliations
    boards = {
        b["board_code"]: b
        for b in c_super.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-boards").json()["items"]
    }
    cbse_id = boards["CBSE"]["id"]
    cbse_tv_id = boards["CBSE"]["templates"][0]["latest_version_id"]
    assert c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/academic-configs/from-template",
        json={
            "template_version_id": cbse_tv_id,
            "config_code": "AY2026",
            "name": "CBSE 2026",
            "effective_from": "2026-04-01",
        },
    ).status_code == 201
    assert c_super.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations").json()["items"] == []

    # Create + activate CBSE affiliation and State Recognition (multiple legitimate records)
    aff1 = c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations",
        json={
            "record_kind": "AFFILIATION",
            "academic_board_id": cbse_id,
            "authority_name": "CBSE",
            "affiliation_number": "430001",
            "category": "SENIOR_SECONDARY",
            "applicable_levels": ["PRIMARY", "SECONDARY", "SENIOR_SECONDARY"],
            "effective_from": "2021-04-01",
            "valid_until": "2026-03-31",
            "change_reason": "5-year CBSE affiliation",
        },
    )
    assert aff1.status_code == 201
    aff1_id = aff1.json()["id"]
    assert c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations/{aff1_id}/activate",
        json={"expected_row_version": 1},
    ).status_code == 200

    rec1 = c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations",
        json={
            "record_kind": "RECOGNITION",
            "authority_name": "State Education Department",
            "affiliation_number": "REC-GJ-9001",
            "effective_from": "2020-06-01",
            "change_reason": "State recognition",
        },
    )
    assert rec1.status_code == 201

    # Renew aff1 -> preserves historical RENEWED record and creates new ACTIVE record
    ren = c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations/{aff1_id}/renew",
        json={
            "expected_row_version": 2,
            "effective_from": "2026-04-01",
            "valid_until": "2031-03-31",
            "change_reason": "5-year renewal",
        },
    )
    assert ren.status_code == 200
    assert ren.json()["status"] == "DRAFT"
    act_ren = c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations/{ren.json()['id']}/activate",
        json={"expected_row_version": ren.json()["row_version"]},
    )
    assert act_ren.status_code == 200
    assert act_ren.json()["status"] == "ACTIVE"

    all_affs = c_super.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/affiliations").json()["items"]
    assert len(all_affs) == 3
    old_row = next(a for a in all_affs if a["id"] == aff1_id)
    assert old_row["status"] == "RENEWED"
    assert old_row["superseded_by_id"] == ren.json()["id"]

    # School 2 does not see School 1 affiliations
    assert c_super.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/affiliations").json()["items"] == []


def test_sch028_committees_appointments_auth_separation_and_inactive_school(sessions: Sessions) -> None:
    tenant = sup.make_tenant(sessions, "CommOrg")
    org_id = tenant.organization.id
    s1, s2 = tenant.schools[0], tenant.schools[1]

    staff = sup.make_person(sessions, tenant, "comm_staff")
    staff_role = sup.make_role(sessions, tenant, "comm_role", ("committee.view", "committee.manage"))
    sup.give(sessions, tenant.context, staff, staff_role, s1)

    c_staff = _client_for(sessions)
    c_staff.cookies.set("school_erp_session", _bind_and_issue(sessions, staff.user_id, "staff-comm"))
    c_super = _client_for(sessions)
    c_super.cookies.set("school_erp_session", _bind_and_issue(sessions, tenant.context.actor_user_id, "super-comm"))

    # Create SMC committee in School 1
    smc = c_staff.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees",
        json={
            "body_code": "SMC_2026",
            "name": "School Management Committee",
            "body_type": "SMC",
            "description": "Statutory SMC",
        },
    )
    assert smc.status_code == 201
    smc_id = smc.json()["id"]

    # Register both an institutional member and an external parent (no ERP account)
    p_member = c_staff.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committee-people",
        json={
            "person_type": "INSTITUTIONAL_MEMBER",
            "membership_id": staff.membership.id,
            "full_name": "Staff Representative",
        },
    )
    assert p_member.status_code == 201

    p_ext = c_staff.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committee-people",
        json={
            "person_type": "EXTERNAL_PERSON",
            "full_name": "External Parent Rep",
            "contact_email": "parent.rep@example.com",
        },
    )
    assert p_ext.status_code == 201
    ext_id = p_ext.json()["id"]

    # Appoint external person as Chairperson
    appt = c_staff.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{smc_id}/appointments",
        json={
            "person_id": ext_id,
            "designation": "CHAIRPERSON",
            "is_office_bearer": True,
            "appointed_on": "2026-04-01",
            "effective_from": "2026-04-01",
            "tenure_label": "2026-2028",
        },
    )
    assert appt.status_code == 201
    appt_id = appt.json()["id"]

    # Duplicate overlapping active appointment refused
    dup_appt = c_staff.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{smc_id}/appointments",
        json={
            "person_id": ext_id,
            "designation": "CHAIRPERSON",
            "is_office_bearer": True,
            "appointed_on": "2026-05-01",
            "effective_from": "2026-05-01",
        },
    )
    assert dup_appt.status_code == 409

    # Verify external person was NOT granted any ERP membership or role assignment
    with sessions() as db:
        members_count = db.scalars(
            select(OrganizationMembership.id).where(OrganizationMembership.organization_id == org_id)
        ).all()
        # Only super_admin + staff exist
        assert len(members_count) == 2

    # End appointment -> history preserved, staff ERP roles untouched
    ended = c_staff.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees/{smc_id}/appointments/{appt_id}/end",
        json={
            "expected_row_version": 1,
            "effective_to": "2026-12-31",
            "end_reason": "Tenure completed",
        },
    )
    assert ended.status_code == 200
    assert ended.json()["status"] == "ENDED"

    with sessions() as db:
        staff_ra = db.scalars(
            select(RoleAssignment.status).where(
                RoleAssignment.organization_id == org_id,
                RoleAssignment.membership_id == staff.membership.id,
            )
        ).all()
        assert staff_ra == ["ACTIVE"]

        # Personal email is NOT leaked into audit_event changes_json
        person_ev = db.scalar(
            select(AuditEvent).where(
                AuditEvent.organization_id == org_id,
                AuditEvent.action_code == "institutional_person.created",
                AuditEvent.subject_id == ext_id,
            )
        )
        assert person_ev is not None
        assert "contact_email" not in (person_ev.changes_json or {})

    # Cross-School isolation
    assert c_staff.get(f"/api/v1/organizations/{org_id}/schools/{s2.id}/committees").status_code == 403

    # Inactive School: .view allowed, mutations refused
    assert c_super.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/lifecycle",
        json={"target_status": "INACTIVE", "reason": "Inactive test", "expected_row_version": s1.row_version},
    ).status_code == 200
    assert c_staff.get(f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees").status_code == 200
    assert c_staff.post(
        f"/api/v1/organizations/{org_id}/schools/{s1.id}/committees",
        json={"body_code": "PTA_2026", "name": "PTA", "body_type": "PTA"},
    ).status_code == 403
