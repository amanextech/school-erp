"""SCH-015 / F-33: authorization boundaries across every organization operation.

Organization A is populated through the API, then every operation under
``/api/v1/organizations/{organization_id}`` is attempted by each wrong actor. A wrong
actor must be refused (401, 403 or 404), must not be shown A's marked data, and must
leave every business table of the database unchanged.
"""

from __future__ import annotations

import importlib
import inspect
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from functools import cache

import pytest

from app.authn.models import AccountRecoveryCase
from app.authz import service as authz
from app.authz.context import ScopeType, SupportContext
from app.authz.permissions import CATALOGUE, SUPPORT_GRANTABLE
from app.errors import ServiceError
from app.main import create_app
from app.platform import admin as platform_admin
from app.platform import support
from app.platform.models import SUPPORT
from tests import org_support as sup
from tests.org_support import Sessions, verify_operator_email
from tests.test_residual_002_governance_documents import (
    GOV_PERMS,
    PDF_BYTES,
    _actor,
    _client,
    _ws,
    isolated_storage,  # noqa: F401  (fixture)
)
from tests.test_residual_003_remediation import SCHOOL_PERMS, Env
from tests.business_date import business_today

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PREFIX = "/api/v1/organizations/{organization_id}"
MARK = "ZZSECRET"
TODAY = business_today()
REFUSED = {401, 403, 404}
INSTITUTIONAL_PERMS = tuple(sorted(set(SCHOOL_PERMS) | set(GOV_PERMS)))
STUDENT_PERMS = tuple(sorted(code for code in CATALOGUE if code.startswith("student")))
# The wrong actors hold every one of these where they do belong, so that a refusal is
# about their school, organization or time, not about a permission they never had.
ALL_PERMS = tuple(sorted(set(INSTITUTIONAL_PERMS) | set(STUDENT_PERMS)))

# Path parameter -> the table its id names. Where one name serves two resources, the
# path segment before it decides.
TABLES = {
    "invitation_id": "user_invitation", "assignment_id": "role_assignment",
    "membership_id": "organization_membership", "role_id": "role", "school_id": "school",
    "campus_id": "campus", "admin_id": "campus_administrator", "grant_id": "support_access_grant",
    "config_id": "school_academic_config", "year_id": "academic_year", "term_id": "academic_term",
    "entry_id": "academic_calendar_entry", "department_id": "academic_department",
    "stream_id": "academic_stream", "level_id": "academic_level", "class_id": "academic_class",
    "section_id": "academic_section", "medium_id": "teaching_medium",
    "subject_id": "academic_subject", "offering_id": "curriculum_offering",
    "group_id": "subject_group", "item_id": "subject_group_item",
    "pattern_id": "school_working_pattern", "shift_id": "school_shift",
    "plan_id": "academic_capacity_plan", "building_id": "campus_building",
    "floor_id": "campus_floor", "facility_id": "campus_facility", "run_id": "academic_rollover_run",
    "batch_id": "bulk_import_batch", "setting_id": "school_setting",
    "identifier_id": "institutional_identifier", "affiliation_id": "school_affiliation",
    "body_id": "institutional_body", "appointment_id": "institutional_appointment",
    "document_id": "institutional_document", "version_id": "institutional_document_version",
    "profile_id": "institutional_branding_profile", "scheme_id": "numbering_scheme",
    "person_id": "institutional_person",
    "requirement_id": "compliance_requirement", "link_id": "institutional_document_link",
    "student_id": "student",  # STUDENT FOUNDATION
    "relationship_id": "student_guardian_relationship",
    "contact_id": "student_emergency_contact",
    "student_identifier_id": "student_identifier",
    "register_entry_id": "general_register_entry",
    "student_enrollment_id": "student_enrollment",
    "subject_enrollment_id": "student_subject_enrollment",
    "record_access_id": "staff_record_access",
    "academic_year_id": "academic_year",
    "exception_id": "student_eligibility_exception",
}
BY_SEGMENT = {
    ("recovery-cases", "case_number"): "account_recovery_case",  # AUTH-034
    ("academic-templates", "template_id"): "academic_template",
    ("trust-templates", "template_id"): "academic_template",
    ("approval-policy-rules", "rule_id"): "approval_policy_rule",
    ("academic-progression-rules", "rule_id"): "academic_progression_rule",
    ("approvals", "request_id"): "approval_request",
    ("privacy-requests", "request_id"): "privacy_request",
    ("campus-associations", "association_id"): "academic_campus_association",
    ("facility-associations", "association_id"): "academic_facility_association",
    ("policies", "version_id"): "policy_version",
    ("student-duplicate-cases", "case_id"): "student_duplicate_case",  # STUDENT FOUNDATION
    ("student-eligibility-rules", "rule_id"): "student_eligibility_rule",
    ("student-transfers", "transfer_id"): "student_transfer",
    ("certificates", "certificate_id"): "student_certificate",
    ("student-imports", "job_id"): "student_import_job",
    ("student-identity-matches", "case_id"): "student_identity_match_case",
    ("student-processing-purposes", "purpose_id"): "student_processing_purpose",
    ("student-privacy-requests", "request_id"): "student_privacy_request",
    ("student-retention-policies", "policy_id"): "student_retention_policy",
    ("student-retention-holds", "hold_id"): "student_retention_hold",
    ("student-government-id-types", "type_id"): "student_government_id_type",
    ("student-regulatory-mappings", "mapping_id"): "student_regulatory_mapping",
}
# Path parameters that are not row ids: a real report kind, a published exchange schema and
# the first row of the seeded import job.
PATH_LITERALS = {"template_code": "SCHOOL_PRINCIPAL", "entity_type": "ACADEMIC_DEPARTMENT", "kind": "REGISTER", "code": "student.core",
                 "version": "1", "row_number": "1", "override_id": "1", "rule_id": "1", "delegation_id": "1"}
# Student documents share the ``document_id`` name with institutional documents.
# Recovery cases are addressed by case number, not by row id.
CASE_NUMBER = "AR-SWEEP001"
STUDENT_DOCUMENT = "student_document"
STUDENT_EXTRA = {STUDENT_DOCUMENT, "related_person"}
ENTITY_TYPE = "ACADEMIC_DEPARTMENT"
# The organization's own lifecycle and first administrator are platform authority.
PLATFORM_OWNER_OPERATIONS = {"/activate", "/deactivate", "/super-admins/first"}
# Server-wide catalogues every member of the organization may read.
MEMBER_CATALOGUES = {("GET", "/approvals/types")}
# The test-only approval type of the ``approval_policy`` fixture.
APPROVAL = {"request_type": "TEST_SCHOOL_CHANGE", "target_kind": "TEST_TARGET",
            "requested_action": "TEST_CHANGE", "scope_type": "SCHOOL", "target_id": 1}
# Rows that record the attempts themselves, or move on every authenticated request.
IGNORED_TABLES = {
    "audit_event", "security_event", "platform_audit_event", "platform_security_event",
    "auth_session", "authorization_clock", "workspace_context", "alembic_version",
}


def iso(value: date) -> str:
    return value.isoformat()


@cache
def spec() -> dict:
    return create_app().openapi()


def operations() -> list[tuple[str, str, dict]]:
    return [
        (method.upper(), path, operation)
        for path, found in spec()["paths"].items()
        if path == PREFIX or path.startswith(PREFIX + "/")
        for method, operation in found.items()
    ]


# -- Organization A --------------------------------------------------------------


def support_operator(sessions: Sessions, email: str) -> int:
    migrator = sessions.kw["info"]["migrator"]
    operator = sup.run(migrator, platform_admin.add_operator, login_email=email, role_code=SUPPORT)
    verify_operator_email(sessions, operator.user_id)
    return operator.user_id


class World:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions
        self.env = env = Env(sessions, "A15", ALL_PERMS)
        self.org = env.org_id
        self.s1, self.s2 = env.s1.id, env.s2.id
        # Every School of the Trust, including the third one created below, has Student
        # Management: a refusal in this file must come from authorization, not from a
        # missing subscription.
        sup.grant_module_entitlement(sessions, self.org)
        self.failed: list[str] = []
        self._populate()
        self._populate_recovery_case()
        self.ids = self._collect()

    def _post(self, path: str, body: dict, **extra) -> dict:
        env = self.env
        url = path if path.startswith("/api/") else f"{env.base}{path}"
        for client, headers in ((env.cm, env.hm), (env.admin, env.ha)):
            response = client.post(url, headers=headers, **({"json": body} if body is not None else extra))
            if response.status_code < 300:
                return response.json() if response.content else {}
        self.failed.append(f"POST {url.replace(env.org_url, 'ORG')}: {response.status_code} {response.text[:200]}")
        return {}

    def _populate_recovery_case(self) -> None:
        """An open case of a Trust member, so the recovery routes name a real record."""
        person = sup.make_person(self.sessions, self.env.tenant, "a15recover")
        with self.sessions.kw["info"]["authority"]() as session:
            session.add(AccountRecoveryCase(
                case_number=CASE_NUMBER, user_id=person.user_id, organization_id=self.org,
                secret_hash=bytes(32), status="REQUESTED",
                expires_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(days=1),
            ))
            session.commit()

    def _populate(self) -> None:
        env, post = self.env, self._post
        org, today = env.org_url, iso(TODAY)
        config = env.config(f"{MARK}CFG", TODAY - timedelta(days=60))
        draft = env.config(f"{MARK}DRAFT", TODAY + timedelta(days=200), activate=False)
        d = f"/academic-configs/{draft['id']}"
        level = post(f"{d}/levels", {"level_code": "L1", "name": f"{MARK} level"})
        post(f"{d}/streams", {"stream_code": "ST1", "name": f"{MARK} stream"})
        klass = post(f"{d}/classes", {"class_code": "C1", "name": f"{MARK} class", "level_id": level.get("id")})
        section = post(f"{d}/sections", {"class_id": klass.get("id"), "section_code": "A", "name": f"{MARK} sec"})
        subject = post("/subjects", {"subject_code": "ZZS", "name": f"{MARK} subject", "category": "CORE"})
        offering = post(f"{d}/curriculum-offerings", {"subject_id": subject.get("id")})
        group = post(f"{d}/subject-groups", {"group_code": "G1", "name": f"{MARK} group"})
        post(f"{d}/subject-groups/{group.get('id')}/items", {"offering_id": offering.get("id")})
        medium = post("/teaching-mediums", {"medium_code": "ZZM", "name": f"{MARK} medium"})
        post(f"{d}/medium-assignments", {"medium_id": medium.get("id"), "target_kind": "CONFIG"})
        year = env.year(f"{MARK}Y", TODAY - timedelta(days=30), TODAY + timedelta(days=300), config["id"])
        post(f"/academic-years/{year['id']}/terms",
             {"term_code": "T1", "name": f"{MARK} term", "starts_on": today, "ends_on": iso(TODAY + timedelta(days=60))})
        post(f"/academic-years/{year['id']}/calendar-entries",
             {"title": f"{MARK} holiday", "entry_type": "HOLIDAY", "starts_on": today, "ends_on": today})
        post("/academic-departments", {"department_code": "DEP", "name": f"{MARK} dept"})
        post("/academic-progression-rules",
             {"config_id": draft["id"], "rule_name": f"{MARK} rule", "source_class_id": klass.get("id"),
              "target_class_id": klass.get("id"), "outcome_type": "RETAIN", "effective_from": today})
        post("/working-patterns",
             {"pattern_code": "WP", "name": f"{MARK} pattern", "pattern_type": "WEEKLY",
              "weekdays": ["MON"], "effective_from": today})
        post("/shifts", {"shift_code": "SH", "name": f"{MARK} shift", "start_time_local": "08:00",
                         "end_time_local": "14:00", "effective_from": today})
        campus = env.tenant.campuses[0].id
        post("/campus-assignments", {"campus_id": campus, "starts_on": today})
        post(f"{org}/approvals", {**APPROVAL, "school_id": self.s1, "reason": MARK})
        post(f"{org}/campuses/{campus}/administrators", {"membership_id": env.mgr.membership.id})
        building = post(f"{org}/campuses/{campus}/buildings", {"building_code": "B1", "name": f"{MARK} block"})
        post(f"{org}/campuses/{campus}/buildings/{building.get('id')}/floors", {"floor_code": "F1", "label": f"{MARK}"})
        facility = post(f"{org}/campuses/{campus}/facilities",
                        {"facility_code": "R1", "name": f"{MARK} room", "facility_type": "CLASSROOM",
                         "building_id": building.get("id")})
        post(f"{d}/campus-associations", {"target_kind": "CONFIG", "campus_id": campus, "effective_from": draft["effective_from"]})
        post(f"{d}/facility-associations",
             {"target_kind": "CONFIG", "campus_id": campus, "facility_id": facility.get("id"),
              "effective_from": draft["effective_from"]})
        post("/capacity-plans", {"academic_year_id": year["id"], "config_id": config["id"],
                                 "scope_level": "SCHOOL", "planned_capacity": 40})
        post(f"{org}/policies", {"policy_code": "calendar.default_week_start_day", "scope_type": "SCHOOL",
                                 "school_id": self.s1, "value_json": {"value": "SUNDAY"}, "change_reason": MARK,
                                 "effective_from": today})
        post(f"{org}/school-settings", {"setting_key": "working_days", "scope_type": "SCHOOL",
                                        "school_id": self.s1, "value_json": {"value": ["MON"]},
                                        "effective_from": today, "change_reason": MARK})
        post(f"{org}/approval-policy-rules",
             {"scope_type": "SCHOOL", "school_id": self.s1, "rule_code": "ZZ", "target_kind": "SCHOOL",
              "action_code": "update", "create_permission": "school.manage",
              "approve_permission": "school.manage", "effective_from": today, "change_reason": MARK})
        post("/regulatory-identifiers",
                          {"identifier_type": "UDISE_PLUS", "identifier_value": f"{MARK}1", "issuing_authority": "A",
                           "effective_from": today, "change_reason": MARK})
        post("/affiliations",
                           {"record_kind": "AFFILIATION", "authority_name": f"{MARK} board",
                            "affiliation_number": "1", "effective_from": today, "change_reason": MARK})
        body = post("/committees", {"body_code": "SMC", "name": f"{MARK} committee", "body_type": "SMC"})
        person = post("/committee-people", {"person_type": "EXTERNAL_PERSON", "full_name": f"{MARK} person"})
        post(f"/committees/{body.get('id')}/appointments",
             {"person_id": person.get("id"), "designation": "Member", "appointed_on": today, "effective_from": today})
        evidence = post("/documents", None, data={"category": "AFFILIATION_EVIDENCE", "title": f"{MARK} doc"},
                        files={"file": ("c.pdf", PDF_BYTES, "application/pdf")})
        # SCH-029-R1: an active School requirement with one associated document.
        requirement = post("/document-requirements", {
            "requirement_code": "ZZ_REQ", "name": f"{MARK} requirement", "category": "AFFILIATION_EVIDENCE",
            "designation": "MANDATORY", "effective_from": today, "change_reason": MARK})
        if requirement.get("id"):
            post(f"/document-requirements/{requirement['id']}/activate",
                 {"expected_row_version": requirement["row_version"]})
            post(f"/document-requirements/{requirement['id']}/evidence",
                 {"document_id": evidence.get("document", {}).get("id")})
        post("/branding-profiles", {"profile_name": f"{MARK} brand", "effective_from": today, "change_reason": MARK})
        # STUDENT FOUNDATION: two look-alike students, a document for one, and an open case.
        first = post("/students", {"full_name": f"{MARK} Student", "date_of_birth": "2014-04-04"})
        twin = post("/students", {"full_name": f"{MARK} Studant", "date_of_birth": "2014-04-04",
                                  "duplicate_acknowledgement_reason": MARK})
        if first.get("id"):
            post(f"/students/{first['id']}/documents", None,
                 data={"category": "OTHER", "title": f"{MARK} sdoc"},
                 files={"file": ("s.pdf", PDF_BYTES, "application/pdf")})
        if twin.get("id"):
            post(f"/students/{twin['id']}/duplicate-scan", None)
        if first.get("id"):
            guardian = post(f"/students/{first['id']}/guardians",
                            {"new_person": {"full_name": f"{MARK} Guardian", "mobile_number": "+91 90000 00001"},
                             "relationship_type": "MOTHER"})
            post(f"/students/{first['id']}/emergency-contacts",
                 {"new_person": {"full_name": f"{MARK} Contact"}, "relationship_label": "Uncle", "priority": 1})
        if first.get("id"):
            for registry, prefix in (("ADMISSION_NO", "ADM-"), ("GR_NO", "GR-")):
                scheme = post("/numbering-schemes", {"scheme_code": registry[:3], "reference_type": registry,
                                                     "prefix": prefix, "padding_width": 4, "start_number": 1,
                                                     "format_pattern": "{PREFIX}{SEQ}", "reset_policy": "NEVER",
                                                     "effective_from": iso(TODAY - timedelta(days=30))})
                if scheme.get("id"):
                    post(f"/numbering-schemes/{scheme['id']}/activate",
                         {"expected_row_version": scheme.get("row_version", 1)})
            post(f"/students/{first['id']}/identifiers/allocate", {"registry": "ADMISSION_NO"})
            post(f"/students/{first['id']}/register", {})
            post(f"/students/{first['id']}/identifiers/allocate", {"registry": "GR_NO"})
            # STU-006: a year on the draft configuration, an enrollment and its placement.
            enrol_year = post("/academic-years", {
                "year_code": f"{MARK}Y2", "name": f"{MARK}Y2", "starts_on": iso(TODAY + timedelta(days=201)),
                "ends_on": iso(TODAY + timedelta(days=400)), "academic_config_id": draft["id"]})
            enrolled = post(f"/students/{first['id']}/enrollments",
                            {"academic_year_id": enrol_year.get("id"), "started_on": iso(TODAY + timedelta(days=201))})
            if enrolled.get("id") and klass.get("id"):
                post(f"/students/{first['id']}/enrollments/{enrolled['id']}/placements",
                     {"class_id": klass["id"], "section_id": section.get("id")})
                # STU-IMPL-005: a subject enrollment, an eligibility rule and a waiver of it.
                if offering.get("id"):
                    post(f"/students/{first['id']}/enrollments/{enrolled['id']}/subjects",
                         {"offering_id": offering["id"]})
                rule = post("/student-eligibility-rules",
                            {"rule_code": "ZZ-AGE", "name": f"{MARK} rule", "rule_type": "MIN_AGE",
                             "threshold_years": 60, "allows_exception": True})
                if rule.get("id"):
                    post(f"/students/{first['id']}/enrollments/{enrolled['id']}/eligibility-exceptions",
                         {"rule_id": rule["id"], "reason": MARK})
        if first.get("id") and twin.get("id"):
            self._populate_student_records(first["id"], twin["id"])
        post("/numbering-schemes", {"scheme_code": "NS", "reference_type": "CUSTOM", "padding_width": 3,
                                    "start_number": 1, "format_pattern": "{SEQ}", "reset_policy": "NEVER",
                                    "effective_from": today})
        # A record exception that has not started yet, so it restricts nothing here.
        if first.get("id"):
            post("/record-access",
                 {"membership_id": env.mgr.membership.id, "effect": "DENY", "target_kind": "STUDENT",
                  "student_id": first["id"], "starts_on": iso(TODAY + timedelta(days=200)), "reason": MARK})
        operator = support_operator(self.sessions, "support@platform.test")
        granted = env.admin.post(
            f"{org}/support-grants", headers={**env.ha, "Idempotency-Key": str(uuid.uuid4())},
            json={"operator_user_id": operator, "reason": MARK, "actions": ["school.view"],
                  "scope_type": "SCHOOL", "school_id": self.s1,
                  "expires_at": (datetime.now(UTC) + timedelta(hours=2)).isoformat()},
        )
        if granted.status_code >= 300:
            self.failed.append(f"support grant: {granted.status_code} {granted.text[:200]}")
        post("/api/v1/account/privacy-requests",
             {"category": "ACCESS",
              "processing_context": "INSTITUTIONAL", "organization_id": self.org, "details": MARK})
        post("/academic-rollovers",
             {"source_academic_year_id": year["id"], "destination_year_code": "NEXT",
              "destination_year_name": f"{MARK} next", "destination_starts_on": iso(TODAY + timedelta(days=301)),
              "destination_ends_on": iso(TODAY + timedelta(days=600)), "destination_config_code": "NEXTCFG",
              "destination_config_name": f"{MARK} next", "selected_categories": ["CONFIG_HIERARCHY"],
              "idempotency_key": str(uuid.uuid4())})
        post("/bulk-master-data/import/execute", None,
             data={"entity_type": ENTITY_TYPE, "template_version": "1.0", "idempotency_key": str(uuid.uuid4())},
             files={"file": ("d.csv", f"department_code,name\nIMP,{MARK}\n".encode(), "text/csv")})
        post(f"{org}/super-admins/invitations",
             {"invited_email": "zz@invite.test", "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()})

    def _populate_student_records(self, first: int, twin: int) -> None:
        """One real School-1 record behind every other Student route, so a wrong actor is
        refused on a resource that exists rather than on an invented id."""
        env, post, today = self.env, self._post, iso(TODAY)
        # School 1's ids are later offered to School 2's administrator, so School 2 must be
        # party to none of them: the transfer and the look-alike use a third school.
        third = post(f"{env.org_url}/schools", {"school_code": "S3", "legal_name": "Synthetic third school",
                                                "display_name": "Third school"}).get("id")
        self.first_student = first
        post("/student-transfers", {"student_id": twin, "destination_school_id": third,
                                    "effective_on": today, "reason": MARK})
        # A certificate belongs to a student who has left.
        leaver = post("/students", {"full_name": f"{MARK} Leaver", "date_of_birth": "2013-02-02"})
        post(f"/students/{leaver.get('id')}/register", {})
        post(f"/students/{leaver.get('id')}/identifiers/allocate", {"registry": "ADMISSION_NO"})
        post(f"/students/{leaver.get('id')}/withdrawal", {"reason": MARK})
        config = post("/student-certificate-configs",
                      {"certificate_type": "LEAVING", "title": f"{MARK} certificate",
                       "field_keys": ["student_name", "school_name", "left_on"]})
        post(f"/student-certificate-configs/{config.get('id')}/activate",
             {"approval_reference": MARK, "expected_row_version": config.get("row_version", 1)})
        scheme = post("/numbering-schemes", {"scheme_code": "CER", "reference_type": "CERTIFICATE",
                                             "prefix": "TC-", "padding_width": 4, "start_number": 1,
                                             "format_pattern": "{PREFIX}{SEQ}", "reset_policy": "NEVER",
                                             "effective_from": iso(TODAY - timedelta(days=30))})
        post(f"/numbering-schemes/{scheme.get('id')}/activate",
             {"expected_row_version": scheme.get("row_version", 1)})
        post(f"/students/{leaver.get('id')}/certificates", {"certificate_type": "LEAVING"})
        rows = f"full_name,date_of_birth\n{MARK} Imported,2014-05-05\n".encode()
        post("/student-imports", None, files={"file": ("s.csv", rows, "text/csv")})
        # A look-alike at the third school gives the identity search something to find.
        post(f"{env.org_url}/schools/{third}/students",
             {"full_name": f"{MARK} Student", "date_of_birth": "2014-04-04",
              "duplicate_acknowledgement_reason": MARK})
        post(f"/students/{first}/identity-matches/search", {})
        post("/student-processing-purposes",
             {"purpose_code": "ZZ_PHOTO", "description": MARK, "lawful_basis": "CONSENT",
              "policy_reference": MARK, "notice_version": "1"})
        post("/student-privacy-requests",
             {"student_id": first, "category": "ACCESS", "requester_kind": "STUDENT", "details": MARK})
        post("/student-retention-policies",
             {"data_category": "IDENTITY", "retention_basis": MARK, "retention_days": 365,
              "clock_start": "SCHOOL_RECORD_END", "effective_from": today})
        post(f"/students/{first}/retention-holds", {"hold_kind": "INSTITUTIONAL", "reason": MARK})
        post("/student-government-id-types",
             {"type_code": "STATEID", "display_name": f"{MARK} id", "authority_name": MARK,
              "min_length": 4, "max_length": 12, "character_class": "NUMERIC"})
        post("/student-regulatory-mappings",
             {"mapping_code": "ZZ-RETURN", "name": f"{MARK} return", "authority_name": MARK,
              "reporting_context": MARK,
              "fields": [{"source": "FULL_NAME", "target": "Name", "required": True}]})

    def _collect(self) -> dict[str, int]:
        ids = {}
        for table in set(TABLES.values()) | set(BY_SEGMENT.values()) | STUDENT_EXTRA:
            clauses = []
            columns = {row[0] for row in sup.sql(self.sessions, f"SHOW COLUMNS FROM {table}")}
            values = {"o": self.org, "s": self.s1}
            if table == "school":
                ids[table] = self.s1
                continue
            if table == "academic_template":  # the product-seeded catalogue; Trust templates are per Trust (TRUST-018)
                ids[table] = sup.sql(self.sessions, "SELECT MIN(id) FROM academic_template WHERE organization_id IS NULL")[0][0]
                continue
            if "organization_id" in columns:
                clauses.append("organization_id = :o")
            if "student_id" in columns and table not in ("student_transfer", "student_certificate"):
                clauses.append("student_id = :f")
                values["f"] = self.first_student
            if "school_id" in columns:
                clauses.append("(school_id = :s OR school_id IS NULL)")
            where = " AND ".join(clauses) or "1 = 1"
            found = sup.sql(self.sessions, f"SELECT MAX(id) FROM {table} WHERE {where}", **values)[0][0]
            if found is not None:
                ids[table] = found
        ids["account_recovery_case"] = CASE_NUMBER
        ids["student"] = self.first_student
        ids["certificate_student"] = sup.sql(
            self.sessions, "SELECT MAX(student_id) FROM student_certificate WHERE organization_id = :o", o=self.org
        )[0][0]
        ids["organization_membership"] = self.env.mgr.membership.id
        ids["campus"] = self.env.tenant.campuses[0].id
        ids["school_academic_config"] = sup.sql(
            self.sessions, "SELECT id FROM school_academic_config WHERE config_code = :c", c=f"{MARK}DRAFT"
        )[0][0]
        return ids

    def row_version(self, table: str, ident: int) -> int:
        columns = {row[0] for row in sup.sql(self.sessions, f"SHOW COLUMNS FROM {table}")}
        if "row_version" not in columns:
            return 1
        found = sup.sql(self.sessions, f"SELECT row_version FROM {table} WHERE id = :i", i=ident)
        return found[0][0] if found else 1

    def fingerprint(self) -> dict[str, tuple]:
        tables = [
            r[0] for r in sup.sql(self.sessions, "SHOW TABLES")
            if r[0] not in IGNORED_TABLES and not r[0].startswith("_t_")
        ]
        rows = sup.sql(self.sessions, "CHECKSUM TABLE " + ", ".join(f"`{t}`" for t in tables))
        assert len(rows) == len(tables)
        return {table: tuple(row) for table, row in zip(tables, rows, strict=True)}


def table_for(path: str, name: str) -> str | None:
    if name == "student_id" and "{certificate_id}" in path:
        return "certificate_student"  # the student who left, not the one still enrolled
    before = path.split("{" + name + "}")[0].rstrip("/").split("/")[-1]
    if name == "document_id" and "/students/{student_id}/" in path:
        return STUDENT_DOCUMENT
    if name == "person_id" and "/related-persons/" in path:
        return "related_person"
    return BY_SEGMENT.get((before, name)) or TABLES.get(name)


class Target:
    """Which organization, school and resource ids an attempt names."""

    def __init__(self, world: World, organization: int, school: int) -> None:
        self.world, self.organization, self.school = world, organization, school
        self.unpopulated: set[str] = set()

    def url(self, path: str) -> str:
        def fill(match: re.Match) -> str:
            name = match[1]
            if name == "organization_id":
                return str(self.organization)
            if name == "school_id":
                return str(self.school)
            if name in PATH_LITERALS:
                return PATH_LITERALS[name]
            table = table_for(path, name)
            if table not in self.world.ids:
                self.unpopulated.add(name)
                return "999999"
            return str(self.world.ids[table])

        return re.sub(r"\{(\w+)\}", fill, path)

    def version(self, path: str) -> int:
        names = re.findall(r"\{(\w+)\}", path)
        for name in reversed(names):
            table = table_for(path, name)
            if table and table in self.world.ids:
                ident = self.school if table == "school" else self.world.ids[table]
                return self.world.row_version("student" if table == "certificate_student" else table, ident)
        return self.world.row_version("organization", self.organization)

    def value(self, name: str, schema: dict, path: str):
        components = spec()["components"]["schemas"]
        while "$ref" in schema or "anyOf" in schema:
            if "$ref" in schema:
                schema = components[schema["$ref"].split("/")[-1]]
            else:
                schema = next(s for s in schema["anyOf"] if s.get("type") != "null")
        if name == "expected_row_version":
            return self.version(path)
        if name == "school_id":
            return self.school
        # Values the service checks before it authorizes: they must be valid, or an
        # attempt never reaches the authorization decision being tested.
        valid = {
            "change_reason": "boundary check",
            "scope_type": "SCHOOL",
            "verification_status": "INTERNALLY_REVIEWED",
            "entity_type": ENTITY_TYPE,
            "display_name": "Renamed",
            "outcome_type": "RETAIN",
            "create_permission": "school.manage",
            "approve_permission": "school.manage",
            "pattern_type": "WEEKLY",
        }
        if name == "target_class_id":  # a RETAIN rule names the class it starts from
            return self.world.ids["academic_class"]
        if name in valid:
            return valid[name]
        table = TABLES.get(name) or TABLES.get(name.removeprefix("source_"))
        if name.startswith("target_") and name.removeprefix("target_") in TABLES:
            table = TABLES[name.removeprefix("target_")]
        if name == "template_version_id":
            return 1
        if table in self.world.ids:
            return self.world.ids[table]
        if "enum" in schema:
            return schema["enum"][0]
        kind, form = schema.get("type"), schema.get("format")
        if form == "date":
            return iso(TODAY)
        if form == "date-time":
            return (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        if kind == "integer":
            return max(1, schema.get("minimum", 1))
        if kind == "boolean":
            return False
        if kind == "array":
            item = self.value(name.rstrip("s"), schema.get("items", {}), path)
            fixed = {"permissions": "school.view", "actions": "school.view", "weekdays": "MON"}
            return [fixed.get(name, item)]
        if kind == "object":
            required = set(schema.get("required", []))
            fields = schema.get("properties", {})
            wanted = required | (
                set(fields)
                # An invitation names an email or a mobile; the schema requires neither on its own.
                & {"change_reason", "display_name", "scope_type", "school_id", "target_class_id",
                   "invited_email"}
            )
            return {k: self.value(k, v, path) for k, v in fields.items() if k in wanted}
        if "email" in name:
            return "attack@x.test"
        if name.endswith("_time_local"):
            return "09:00"
        if name == "timezone":
            return "Asia/Kolkata"
        return "ATTACK1"[: schema.get("maxLength", 40)]

    def request(self, client, headers: dict, method: str, path: str, operation: dict):
        url = self.url(path)
        kwargs: dict = {"headers": {**headers, "Idempotency-Key": f"sweep-{method}-{len(url)}"}}
        params = {
            p["name"]: self.value(p["name"], p.get("schema", {}), path)
            for p in operation.get("parameters", [])
            if p["in"] == "query" and p.get("required")
        }
        if params:
            kwargs["params"] = params
        content = operation.get("requestBody", {}).get("content", {})
        if "multipart/form-data" in content:
            schema = content["multipart/form-data"]["schema"]
            while "$ref" in schema:
                schema = spec()["components"]["schemas"][schema["$ref"].split("/")[-1]]
            required = schema.get("required", [])
            data = {k: self.value(k, v, path) for k, v in schema["properties"].items() if k in required and k != "file"}
            data.update({"category": "AFFILIATION_EVIDENCE"} if "category" in data else {})
            kwargs["data"] = data
            kwargs["files"] = {"file": ("x.pdf", PDF_BYTES, "application/pdf")}
        elif content:
            kwargs["json"] = self.value("body", content["application/json"]["schema"], path)
            if path == PREFIX + "/approvals":
                kwargs["json"] = {**APPROVAL, "school_id": self.school, "reason": "boundary check"}
        return client.request(method, url, **kwargs)


def sweep(world: World, target: Target, client, headers: dict, *, only=None) -> list[str]:
    """Attempt each operation; report every answer that is not a clean refusal."""
    before = world.fingerprint()
    wrong: list[str] = []
    for method, path, operation in operations():
        if only is not None and not only(method, path, operation):
            continue
        response = target.request(client, headers, method, path, operation)
        short = path.replace(PREFIX, "ORG").replace("/schools/{school_id}", "/S")
        if response.status_code not in REFUSED:
            wrong.append(f"{response.status_code} {method} {short} :: {response.text[:160]}")
        elif MARK in response.text:
            wrong.append(f"DISCLOSED {method} {short}")
    after = world.fingerprint()
    changed = sorted(t for t in before if before[t] != after.get(t))
    if changed:
        wrong.append(f"DATA CHANGED: {changed}")
    return wrong


def names_a_resource(path: str) -> bool:
    not_records = {"organization_id", "school_id", "template_id", *PATH_LITERALS}
    return bool(set(re.findall(r"\{(\w+)\}", path)) - not_records)


def student_record_route(path: str) -> bool:
    return "/student" in path or "/related-persons" in path


@pytest.fixture
def world(sessions: Sessions, isolated_storage, approval_policy) -> World:  # noqa: F811
    return World(sessions)


def report(findings: dict[str, list[str]]) -> str:
    return "\n".join(f"== {actor} ({len(found)})\n" + "\n".join(found) for actor, found in findings.items() if found)


def test_the_world_is_populated(world: World) -> None:
    missing = sorted({t for t in set(TABLES.values()) | set(BY_SEGMENT.values()) | STUDENT_EXTRA if t not in world.ids})
    assert not world.failed, "\n".join(world.failed)
    assert not missing, f"no real record for: {missing}"
    assert len(operations()) >= 227


def test_wrong_actors_are_refused_everywhere(sessions: Sessions, world: World) -> None:
    env = world.env
    other = sup.make_tenant(sessions, "B15")
    sup.grant_module_entitlement(sessions, other.organization.id)
    other_admin = _client(sessions, other.admin.user_id, "b15-admin")
    other_ws = _ws(other_admin, other.organization.id)
    _m, sibling, sibling_ws = _actor(sessions, env.tenant, "a15sib", ALL_PERMS, env.s2)
    member = sup.make_person(sessions, env.tenant, "a15member")
    nobody = _client(sessions, member.user_id, "a15-member")
    owner = _client(sessions, sup.platform_of(sessions).actor_user_id, "a15-owner")

    _p, plain, plain_ws = _actor(sessions, env.tenant, "a15plain", INSTITUTIONAL_PERMS, env.s1)
    # The sibling and the other organization do read Student records of their own.
    other_school = f"/api/v1/organizations/{other.organization.id}/schools/{other.schools[0].id}"
    assert sibling.get(f"/api/v1/organizations/{world.org}/schools/{world.s2}/students",
                       headers=sibling_ws).status_code == 200
    for route in ("students", "student-reports/REGISTER", "student-reports/REGISTER/export"):
        own = other_admin.get(f"{other_school}/{route}", headers=other_ws)
        assert own.status_code == 200 and MARK not in own.text, (route, own.text[:200])

    at_a = Target(world, world.org, world.s1)
    findings = {
        "school 1 staff without any Student permission": sweep(
            world, at_a, plain, plain_ws, only=lambda m, p, o: student_record_route(p)
        ),
        "other organization, A's address": sweep(world, at_a, other_admin, other_ws),
        "other organization, A's address, no workspace": sweep(world, at_a, other_admin, {}),
        "other organization, own address, A's ids": sweep(
            world, Target(world, other.organization.id, other.schools[0].id), other_admin, other_ws,
            only=lambda m, p, o: names_a_resource(p),
        ),
        "sibling school, school 1": sweep(
            world, at_a, sibling, sibling_ws, only=lambda m, p, o: "{school_id}" in p
        ),
        "sibling school, own school, school 1's ids": sweep(
            world, Target(world, world.org, world.s2), sibling, sibling_ws,
            only=lambda m, p, o: "{school_id}" in p and names_a_resource(p),
        ),
        "member without a role": sweep(
            world, at_a, nobody, {},
            only=lambda m, p, o: (m, p.removeprefix(PREFIX)) not in MEMBER_CATALOGUES,
        ),
        "platform owner without a grant": sweep(
            world, at_a, owner, {},
            only=lambda m, p, o: p.removeprefix(PREFIX) not in PLATFORM_OWNER_OPERATIONS,
        ),
    }
    assert not at_a.unpopulated, f"attempted against invented ids: {sorted(at_a.unpopulated)}"
    assert not any(findings.values()), "\n" + report(findings)


def test_restricted_support_access_over_http(sessions: Sessions, world: World) -> None:
    """A grant with every grantable action opens one read: the organization itself."""
    env = world.env
    operator = support_operator(sessions, "wide@platform.test")
    grant = sup.run(
        sessions, support.authorize_support, env.tenant.context, operator_user_id=operator,
        reason="boundary check", actions=sorted(SUPPORT_GRANTABLE), scope=ScopeType.TENANT,
        expires_at=datetime.now(UTC) + timedelta(hours=2), correlation_id=env.tenant.context.correlation_id,
    )
    client = _client(sessions, operator, "a15-support")
    headers = {"X-Support-Grant-Id": str(grant.id)}
    at_a = Target(world, world.org, world.s1)
    read = client.get(f"/api/v1/organizations/{world.org}", headers=headers)
    assert read.status_code == 200, read.text
    wrong = sweep(
        world, at_a, client, headers, only=lambda m, p, o: not (m == "GET" and p == PREFIX)
    )
    assert not wrong, "\n".join(wrong)


def test_expired_delegation_is_refused_everywhere(sessions: Sessions, world: World) -> None:
    """The appointer's authority ends before the delegate's own end date."""
    env = world.env
    appointer = sup.make_person(sessions, env.tenant, "a15appointer")
    lead = sup.make_role(sessions, env.tenant, "A15LEAD", [*ALL_PERMS, "role.manage", "role.assign"])
    held = sup.give(
        sessions, env.tenant.context, appointer, lead, env.tenant.schools[0],
        ends_at=datetime.now(UTC) + timedelta(days=5),
    )
    worker = sup.make_role(sessions, env.tenant, "A15WORK", ALL_PERMS)
    delegate = sup.make_person(sessions, env.tenant, "a15delegate")
    sup.give(
        sessions, appointer.context, delegate, worker, env.tenant.schools[0],
        ends_at=datetime.now(UTC) + timedelta(days=2),
    )
    client = _client(sessions, delegate.user_id, "a15-delegate")
    headers = _ws(client, world.org, world.s1)
    assert client.get(f"{env.base}/subjects", headers=headers).status_code == 200
    assert client.get(f"{env.base}/students", headers=headers).status_code == 200

    sup.sql(
        sessions,
        "UPDATE role_assignment SET starts_at = starts_at - INTERVAL 1 DAY,"
        " ends_at = UTC_TIMESTAMP(6) - INTERVAL 1 MINUTE WHERE id = :i",
        i=held.id,
    )
    wrong = sweep(
        world, Target(world, world.org, world.s1), client, headers,
        only=lambda m, p, o: (m, p.removeprefix(PREFIX)) not in MEMBER_CATALOGUES,
    )
    assert not wrong, "\n".join(wrong)

    # A revoked delegation, on the Student routes.
    revoked = sup.make_person(sessions, env.tenant, "a15revoked")
    held = sup.give(sessions, env.tenant.context, revoked, worker, env.tenant.schools[0])
    client = _client(sessions, revoked.user_id, "a15-revoked")
    headers = _ws(client, world.org, world.s1)
    assert client.get(f"{env.base}/students", headers=headers).status_code == 200
    sup.run(sessions, authz.revoke_assignment, env.tenant.context, assignment_id=held.id)
    wrong = sweep(
        world, Target(world, world.org, world.s1), client, headers,
        only=lambda m, p, o: student_record_route(p),
    )
    assert not wrong, "\n".join(wrong)


def test_an_inactive_school_accepts_no_change_from_its_own_staff(sessions: Sessions, world: World) -> None:
    env = world.env
    school = env.tenant.schools[0]
    row = sup.sql(sessions, "SELECT row_version FROM school WHERE id = :i", i=school.id)[0][0]
    response = env.admin.post(
        f"{env.base}/lifecycle", headers=env.ha,
        json={"target_status": "INACTIVE", "reason": "boundary check", "expected_row_version": row},
    )
    assert response.status_code == 200, response.text
    at_a = Target(world, world.org, world.s1)
    mutations = lambda m, p, o: m != "GET" and ("{school_id}" in p or "{campus_id}" in p)  # noqa: E731

    before = world.fingerprint()
    wrong = []
    for method, path, operation in operations():
        if not mutations(method, path, operation):
            continue
        answer = at_a.request(env.cm, env.hm, method, path, operation)
        if answer.status_code < 300 or answer.status_code >= 500:
            wrong.append(f"{answer.status_code} {method} {path}")
    after = world.fingerprint()
    changed = sorted(t for t in before if before[t] != after.get(t))
    assert not wrong and not changed, f"{wrong} changed={changed}"

    # History stays readable.
    assert env.cm.get(f"{env.base}/subjects", headers=env.hm).status_code == 200


# A Trust administrator keeps these on an inactive School: reactivating it, and the
# the removal of access from it.
# Removing a member only takes access away, which must stay possible on a closed School.
INACTIVE_SCHOOL_ADMINISTRATION = {"/lifecycle", "/members/{membership_id}/remove"}


def test_an_inactive_school_takes_no_operational_change_from_the_trust(
    sessions: Sessions, world: World
) -> None:
    env = world.env
    row = sup.sql(sessions, "SELECT row_version FROM school WHERE id = :i", i=world.s1)[0][0]
    response = env.admin.post(
        f"{env.base}/lifecycle", headers=env.ha,
        json={"target_status": "INACTIVE", "reason": "boundary check", "expected_row_version": row},
    )
    assert response.status_code == 200, response.text
    at_a = Target(world, world.org, world.s1)
    accepted = []
    for method, path, operation in operations():
        short = path.removeprefix(PREFIX + "/schools/{school_id}")
        if method == "GET" or short == path or short in INACTIVE_SCHOOL_ADMINISTRATION:
            continue
        before = world.fingerprint()
        answer = at_a.request(env.admin, env.ha, method, path, operation)
        after = world.fingerprint()
        changed = sorted(t for t in before if before[t] != after.get(t))
        if answer.status_code >= 500 or changed:
            accepted.append(f"{answer.status_code} {method} {short or '/'} changed={changed}")
    assert not accepted, "\n".join(accepted)


SERVICE_MODULES = (
    "app.academics.service", "app.academics.extended_service", "app.academics.planning_service",
    "app.academics.rollover_service", "app.academics.readiness_service", "app.approvals.service",
    "app.branding.service", "app.bulk_data.service", "app.documents.service",
    "app.facilities.service", "app.governance.service", "app.numbering.service",
    "app.policies.service",
)


def _placeholder(world: World, name: str, annotation: str):
    if name == "organization_id":
        return world.org
    if name == "school_id":
        return world.s1
    for key, table in TABLES.items():
        if name == key and table in world.ids:
            return world.ids[table]
    for kind, value in (
        ("datetime", datetime.now(UTC)), ("date", TODAY), ("bool", False), ("int", 1),
        ("bytes", b"x"), ("dict", {}), ("list", []), ("str", "ATTACK"),
    ):
        if annotation.startswith(kind):
            return value
    return 1


def test_a_support_context_is_refused_cleanly_by_every_module_service(
    sessions: Sessions, world: World
) -> None:
    """No route gives a support operator these services; a caller that did must be
    refused, not crash, and must change nothing."""
    env = world.env
    operator = support_operator(sessions, "services@platform.test")
    grant = sup.run(
        sessions, support.authorize_support, env.tenant.context, operator_user_id=operator,
        reason="boundary check", actions=sorted(SUPPORT_GRANTABLE), scope=ScopeType.TENANT,
        expires_at=datetime.now(UTC) + timedelta(hours=2),
        correlation_id=env.tenant.context.correlation_id,
    )
    acting = SupportContext(actor_user_id=operator, organization_id=world.org, grant_id=grant.id)
    before = world.fingerprint()
    crashed, tried = [], 0
    for module_name in SERVICE_MODULES:
        module = importlib.import_module(module_name)
        for name, function in sorted(vars(module).items()):
            if name.startswith("_") or not inspect.isfunction(function):
                continue
            if inspect.unwrap(function).__module__ != module_name:
                continue
            parameters = list(inspect.signature(function).parameters.values())
            if len(parameters) < 2 or parameters[1].name not in ("ctx", "context"):
                continue
            if "organization_id" not in [p.name for p in parameters]:  # internal helpers
                continue
            kwargs = {
                p.name: _placeholder(world, p.name, str(p.annotation))
                for p in parameters[2:]
                if p.default is inspect.Parameter.empty
            }
            tried += 1
            with sessions() as session:
                try:
                    function(session, acting, **kwargs)
                except ServiceError:
                    pass
                except Exception as error:  # noqa: BLE001 - the point is to list them
                    crashed.append(f"{module_name}.{name}: {type(error).__name__}: {str(error)[:90]}")
                session.rollback()
    print("service functions tried:", tried)
    after = world.fingerprint()
    assert not sorted(t for t in before if before[t] != after.get(t))
    assert tried > 80 and not crashed, f"{tried} tried\n" + "\n".join(crashed)
