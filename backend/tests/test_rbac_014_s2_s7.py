"""RBAC-014-R2 S2-S7: teacher view, history, exceptions, contact privacy and marks contract."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from org_support import Sessions, give, grant_module_entitlement, make_role, run, sql
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from test_rbac_014_s1 import MANAGE, World

from app.authz import overrides as override_service
from app.authz import service as authz
from app.authz.access import resolve
from app.authz.workspaces import list_user_workspaces
from app.api.student_governance_schemas import ImportRowOut
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.students import exchange, importer
from app.students import relationships as rel
from app.students import search as student_search
from app.students import service as student_service
from app.students.academic_ops_models import StudentSubjectEnrollment
from app.students.enrollment_models import StudentEnrollment, StudentEnrollmentPlacement
from app.students.models import (
    Student,
    StudentIdentityVersion,
    StudentPersonalDetail,
    StudentSchoolRecord,
)
from app.students.relationship_models import RelatedPerson, StudentGuardianRelationship
from app.teaching import contacts, exceptions, marks, views
from app.teaching import service as teaching

pytestmark = pytest.mark.integration

STUDENT_VIEWS = (
    "student.view",
    "student_enrollment.view",
    "student_roster.view",
    "student_subject.view",
    "student_relationship.view",
    "student_relationship.contact_view",
)
# An existing permission standing in for the future marks permission.
MARKS = "student_subject.manage"
PHONE = "+919800000001"


def _offering(s, world, ac) -> int:
    return s.scalar(
        text("SELECT id FROM curriculum_offering WHERE config_id = :c AND subject_id = :s"),
        {"c": ac.config, "s": ac.maths},
    )


def _student(world: World, name: str, *, school=None, ac=None, section=None, klass=None,
             year: str = "current", guardian: bool = False) -> int:
    school = school or world.school
    ac = ac or world.ac
    klass = klass or ac.klass
    section = section or (ac.a if klass == ac.klass else None)
    ids = {"organization_id": world.org, "school_id": school.id}
    past = year == "past"
    year_id = ac.past if past else ac.year
    started = ac.past_start if past else ac.today - timedelta(days=60)
    ended = ac.past_end if past else None
    with world.sessions.kw["info"]["migrator"]() as s, s.begin():
        student = Student(organization_id=world.org, origin_school_id=school.id)
        s.add(student)
        s.flush()
        record = StudentSchoolRecord(**ids, student_id=student.id, started_on=started)
        s.add_all([
            record,
            StudentIdentityVersion(
                organization_id=world.org, student_id=student.id, version_number=1,
                full_name=name, date_of_birth=date(2014, 5, 2), change_kind="INITIAL",
            ),
            StudentPersonalDetail(
                organization_id=world.org, student_id=student.id, gender="FEMALE",
                contact_phone="+919700000000",
            ),
        ])
        s.flush()
        enrollment = StudentEnrollment(
            **ids, student_id=student.id, student_school_record_id=record.id,
            academic_year_id=year_id, config_id=ac.config,
            status="ENDED" if past else "ACTIVE", started_on=started, ended_on=ended,
            end_reason="Year complete" if past else None,
            activated_at=datetime(2025, 6, 1, 6, 0),
        )
        s.add(enrollment)
        s.flush()
        s.add(StudentEnrollmentPlacement(
            **ids, student_id=student.id, enrollment_id=enrollment.id, config_id=ac.config,
            class_id=klass, section_id=section, effective_from=started, effective_to=ended,
            status="HISTORICAL" if past else "CURRENT",
        ))
        if klass == ac.klass:
            s.add(StudentSubjectEnrollment(
                **ids, student_id=student.id, enrollment_id=enrollment.id, config_id=ac.config,
                offering_id=_offering(s, world, ac), subject_id=ac.maths,
                selection_kind="MANDATORY", effective_from=started, effective_to=ended,
                status="ENDED" if past else "ACTIVE",
            ))
        if guardian:
            person = RelatedPerson(
                organization_id=world.org, origin_school_id=school.id, full_name=f"Parent of {name}",
                mobile_number=PHONE, email="parent@example.test",
            )
            s.add(person)
            s.flush()
            s.add(StudentGuardianRelationship(
                organization_id=world.org, student_id=student.id, person_id=person.id,
                relationship_type="MOTHER", started_on=started,
            ))
        return student.id


class School(World):
    def __init__(self, sessions: Sessions, label: str):
        super().__init__(sessions, label)
        grant_module_entitlement(sessions, self.org)
        self.subject_teacher = self.person("iyer", self.teach_role, self.school)
        self.other_teacher = self.person("rao", self.teach_role, self.school)
        office_role = make_role(
            sessions, self.tenant, "T_OFFICE",
            STUDENT_VIEWS + ("role.manage", MANAGE, "student_relationship.manage", "student_import.view", "student_report.view"),
        )
        self.office = self.person("office", office_role, self.school)
        clerk_role = make_role(sessions, self.tenant, "T_CLERK", ("student.view", "student_relationship.view"))
        self.clerk = self.person("clerk", clerk_role, self.school)
        self.in_a = _student(self, "Asha Synthetic", guardian=True)
        self.in_b = _student(self, "Bina Synthetic", section=self.ac.b)
        self.in_nine = _student(self, "Chirag Synthetic", klass=self.ac.other_class)
        self.old = _student(self, "Dev Synthetic", year="past", guardian=True)

    def assign(self):
        """Patel is Class Teacher of 7A; Iyer teaches Mathematics to 7A."""
        self.class_row = self.create()
        self.subject_row = self.subject(teacher=self.subject_teacher)

    def read(self, function, person, *args, **kwargs):
        return run(self.sessions, function, self.ctx(person), self.org, self.school.id, *args, **kwargs)

    def admin_in_school(self):
        """A second School administrator, so the first can be restricted."""
        return self.person(
            "deputy", make_role(self.sessions, self.tenant, "T_DEPUTY", ("role.manage",)), self.school
        )

    def set_status(self, person, status: str) -> None:
        version = sql(
            self.sessions, "SELECT row_version FROM organization_membership WHERE id = :i",
            i=person.membership.id,
        )[0][0]
        run(
            self.sessions, authz.set_membership_status, self.admin,
            membership_id=person.membership.id, status=status, expected_row_version=version,
        )

    def names(self, person) -> list[str]:
        return [i["full_name"] for i in self.read(views.my_students, person)["items"]]

    def except_(self, teacher, by=None, **values):
        request = {
            "school_id": self.school.id, "membership_id": teacher.membership.id,
            "effect": "ALLOW", "target_kind": "SECTION", "academic_year_id": self.ac.year,
            "class_id": self.ac.klass, "section_id": self.ac.b, "reason": "Cover duty",
        } | values
        return run(self.sessions, exceptions.grant_record_access, self.ctx(by or self.office), **request)

    def revoke(self, row, by=None):
        return run(
            self.sessions, exceptions.revoke_record_access, self.ctx(by or self.office),
            school_id=self.school.id, record_access_id=row["id"],
            expected_row_version=row["row_version"], reason="No longer needed",
        )


@pytest.fixture
def school(sessions: Sessions) -> School:
    built = School(sessions, "Views")
    built.assign()
    return built


def test_both_teacher_kinds_see_their_class_and_nothing_else(school: School):
    w = school
    for person in (w.teacher, w.subject_teacher):
        assert w.names(person) == ["Asha Synthetic"]
        profile = w.read(views.my_student, person, w.in_a)
        assert profile["date_of_birth"] == date(2014, 5, 2) and profile["gender"] == "FEMALE"
        assert [s["name"] for s in profile["subjects"]] == ["Mathematics"]
        assert [t["teacher_name"] for t in profile["teachers"]] == ["Patel Synthetic", "Iyer Synthetic"]
        assert "contact_phone" not in profile
        for hidden in (w.in_b, w.in_nine, w.old):
            with pytest.raises(NotFound):
                w.read(views.my_student, person, hidden)
        with pytest.raises(NotFound):
            w.read(views.my_students, person, section_id=w.ac.b)
        classes = w.read(views.my_classes, person)
        assert [(c["class_id"], c["section_id"]) for c in classes] == [(w.ac.klass, w.ac.a)]
    assert w.read(views.my_classes, w.teacher)[0]["my_responsibilities"] == ["CLASS_TEACHER"]
    with pytest.raises(AccessDenied):
        w.read(views.my_students, w.other_teacher)


def test_assignment_opens_no_administrative_route_and_offers_a_workspace(school: School):
    w = school
    bare = make_role(w.sessions, w.tenant, "T_BARE", ())
    lone = w.person("shah", bare, w.school)
    w.create(teacher=lone, section_id=w.ac.b)
    for person in (w.teacher, lone):
        with w.sessions() as s, s.begin():
            access = resolve(s, w.ctx(person))
        assert not any(access.allows(code, w.school.id) for code in STUDENT_VIEWS)
        with pytest.raises(AccessDenied):
            w.read(student_service.list_students, person)
        with pytest.raises(AccessDenied):
            w.read(student_service.get_student, person, w.in_a)
    with w.sessions() as s, s.begin():
        offered = list_user_workspaces(s, lone.context.actor_user_id)["workspaces"]
    assert [(x["school_id"], x["permissions"]) for x in offered] == [(w.school.id, [])]
    # Another School of the same Trust is never reached.
    with pytest.raises(AccessDenied):
        run(w.sessions, views.my_students, w.ctx(w.teacher), w.org, w.other_school.id)


def test_lifecycle_and_deny_apply_on_the_next_request(school: School):
    w = school
    run(
        w.sessions, teaching.end_assignment, w.ctx(), school_id=w.school.id,
        assignment_id=w.class_row["id"], expected_row_version=w.class_row["row_version"],
        reason="Changed",
    )
    with pytest.raises(AccessDenied):
        w.names(w.teacher)
    assert w.names(w.subject_teacher) == ["Asha Synthetic"]
    sql(
        w.sessions,
        "INSERT INTO user_permission_override (organization_id, membership_id, permission_id,"
        " effect, scope_type, school_id, starts_at, status, reason, granted_by_user_id, row_version)"
        " SELECT :o, :m, id, 'DENY', 'SCHOOL', :s, '2026-01-01', 'ACTIVE', 'Synthetic', :u, 1"
        " FROM permission WHERE code = 'student.view'",
        o=w.org, m=w.subject_teacher.membership.id, s=w.school.id, u=w.admin.actor_user_id,
    )
    with pytest.raises(AccessDenied):
        w.read(views.my_student, w.subject_teacher, w.in_a)
    assert w.names(w.subject_teacher) == [None]  # roster stays, profiles do not
    w.set_status(w.subject_teacher, "SUSPENDED")
    with pytest.raises(AccessDenied):
        w.names(w.subject_teacher)


def test_history_is_school_wide_read_only_and_keeps_former_teachers(school: School):
    w = school
    w.history(membership_id=None, teacher_name="Mr. Mehta")
    w.history(membership_id=w.other_teacher.membership.id, section_id=w.ac.b)
    years = w.read(views.history_years, w.teacher)
    assert [y["academic_year_id"] for y in years] == [w.ac.past]
    page = w.read(views.history_students, w.teacher, w.ac.past)
    assert (page["total"], page["items"][0]["full_name"]) == (1, "Dev Synthetic")
    record = w.read(views.history_student, w.teacher, w.ac.past, w.old)
    assert set(record) == {
        "student_id", "full_name", "academic_year_id", "placements", "subjects", "teachers"
    }
    assert [s["name"] for s in record["subjects"]] == ["Mathematics"]
    assert all(t["work_email"] is None for t in record["teachers"])
    with pytest.raises(NotFound):
        w.read(views.history_students, w.teacher, w.ac.year)  # the current year is not history
    with pytest.raises(AccessDenied):
        w.read(views.my_student_guardians, w.other_teacher, w.old)

    w.set_status(w.other_teacher, "REVOKED")
    left = {
        t["teacher_name"]: t["left_school"]
        for t in w.read(views.history_teachers, w.teacher, w.ac.past)
    }
    assert left == {"Mr. Mehta": None, "Rao Synthetic": True}


def test_history_needs_a_teaching_relationship_and_survives_a_year_change(school: School):
    w = school
    with pytest.raises(AccessDenied):
        w.read(views.history_years, w.other_teacher)
    # A back-entry alone records the past; it does not make anyone a present teacher.
    w.history(membership_id=w.other_teacher.membership.id, section_id=w.ac.b)
    with pytest.raises(AccessDenied):
        w.read(views.history_years, w.other_teacher)
    # An assignment that ran to its own end in the latest ended year does.
    sql(
        w.sessions,
        "INSERT INTO staff_teaching_assignment (organization_id, school_id, membership_id,"
        " teacher_name_snapshot, academic_year_id, academic_config_id, responsibility, class_id,"
        " starts_on, ends_on, status, reason, created_by_user_id, row_version) VALUES (:o, :s, :m,"
        " 'Rao Synthetic', :y, :c, 'CLASS_TEACHER', :k, :f, :t, 'ACTIVE', 'Ran its course', :u, 1)",
        o=w.org, s=w.school.id, m=w.other_teacher.membership.id, y=w.ac.past, c=w.ac.config,
        k=w.ac.klass, f=w.ac.past_start, t=w.ac.past_end, u=w.admin.actor_user_id,
    )
    assert w.read(views.history_years, w.other_teacher)
    with pytest.raises(AccessDenied):
        w.read(views.my_students, w.other_teacher)


def test_history_eligibility_across_gaps_and_lapses(school: School):
    w = school

    def taught(person, year: int, starts_on: date, ends_on: date) -> None:
        sql(
            w.sessions,
            "INSERT INTO staff_teaching_assignment (organization_id, school_id, membership_id,"
            " teacher_name_snapshot, academic_year_id, academic_config_id, responsibility,"
            " class_id, starts_on, ends_on, status, reason, created_by_user_id, row_version)"
            " VALUES (:o, :s, :m, 'Synthetic', :y, :c, 'CLASS_TEACHER', :k, :f, :t, 'ACTIVE',"
            " 'Ran its course', :u, 1)",
            o=w.org, s=w.school.id, m=person.membership.id, y=year, c=w.ac.config, k=w.ac.klass,
            f=starts_on, t=ends_on, u=w.admin.actor_user_id,
        )

    day = timedelta(days=1)
    # Teaching that stopped before the last ended year began has lapsed.
    lapsed = w.ac.past_start - day
    taught(w.other_teacher, w.ac.past, lapsed - 30 * day, lapsed)
    with pytest.raises(AccessDenied):
        w.read(views.history_years, w.other_teacher)
    # A gap after an assignment in the current year keeps history but no current classes.
    taught(w.other_teacher, w.ac.year, w.ac.today - 10 * day, w.ac.today - day)
    assert w.read(views.history_years, w.other_teacher)
    with pytest.raises(AccessDenied):
        w.read(views.my_students, w.other_teacher)
    # Active staff who never taught get nothing, and a former member loses it at once.
    with pytest.raises(AccessDenied):
        w.read(views.history_years, w.assigner)
    w.set_status(w.other_teacher, "REVOKED")
    with pytest.raises(AccessDenied):
        w.read(views.history_years, w.other_teacher)


def test_additional_access_is_personal_revocable_and_within_authority(school: School):
    w = school
    with pytest.raises(AccessDenied, match="role.manage"):
        w.except_(w.teacher, by=w.assigner)
    governor = w.person(
        "governor", make_role(w.sessions, w.tenant, "T_GOV", ("role.manage",)), w.school
    )
    with pytest.raises(AccessDenied, match="do not hold"):
        w.except_(w.teacher, by=governor)
    with pytest.raises(AccessDenied, match="your own"):
        w.except_(w.office)
    with pytest.raises(NotFound):
        w.except_(w.teacher, academic_year_id=w.other_ac.year, class_id=w.other_ac.klass,
                  section_id=w.other_ac.b)
    with pytest.raises(InvalidInput):
        w.except_(w.teacher, target_kind="STUDENT", academic_year_id=None, class_id=None,
                  section_id=None, student_id=w.in_nine)  # a student grant needs an end
    row = w.except_(w.teacher)
    with pytest.raises(Conflict):
        w.except_(w.teacher)
    assert w.names(w.teacher) == ["Asha Synthetic", "Bina Synthetic"]
    assert w.names(w.subject_teacher) == ["Asha Synthetic"]
    one = w.except_(
        w.teacher, target_kind="STUDENT", academic_year_id=None, class_id=None, section_id=None,
        student_id=w.in_nine, ends_on=w.ac.today,
    )
    assert "Chirag Synthetic" in w.names(w.teacher)
    w.revoke(row)
    w.revoke(one)
    assert w.names(w.teacher) == ["Asha Synthetic"]
    # An ALLOW gives viewing only: no history eligibility and no role permission.
    w.except_(w.other_teacher)
    assert w.names(w.other_teacher) == ["Bina Synthetic"]
    with pytest.raises(AccessDenied):
        w.read(views.history_years, w.other_teacher)


def test_deny_wins_on_teacher_and_existing_student_paths(school: School):
    w = school

    def listed(person):
        return {v.student.id for v in w.read(student_service.list_students, person)[0]}

    assert listed(w.clerk) == {w.in_a, w.in_b, w.in_nine, w.old}
    row = w.except_(
        w.clerk, effect="DENY", target_kind="STUDENT", academic_year_id=None, class_id=None,
        section_id=None, student_id=w.in_a,
    )
    assert listed(w.clerk) == {w.in_b, w.in_nine, w.old}
    found = w.read(student_search.search_students, w.clerk)
    assert found.total == 3
    with pytest.raises(NotFound):
        w.read(student_service.get_student, w.clerk, w.in_a)
    assert w.read(student_service.get_student, w.clerk, w.in_b)
    with pytest.raises(AccessDenied, match="restricted"):
        w.read(rel.list_people, w.clerk, q=None, limit=10, offset=0)
    assert listed(w.office) >= {w.in_a}  # nobody else is affected
    w.revoke(row)
    assert w.in_a in listed(w.clerk)
    w.except_(w.teacher, effect="DENY", section_id=w.ac.a, target_kind="SECTION")
    assert w.names(w.teacher) == []
    # A restricted administrator cannot widen what someone else may see.
    w.except_(
        w.office, by=w.admin_in_school(), effect="DENY", target_kind="STUDENT",
        academic_year_id=None, class_id=None, section_id=None, student_id=w.in_b,
    )
    with pytest.raises(AccessDenied, match="restricted"):
        w.except_(w.other_teacher)


def test_guardian_contacts_need_review_and_respect_restrictions(school: School):
    w = school

    def seen():
        return w.read(views.my_student_guardians, w.teacher, w.in_a)["items"][0]

    def staff_view(person):
        rows = w.read(rel.list_guardians, person, w.in_a, as_of=None, include_history=False)
        return rows[0][1].mobile_number

    assert (seen()["contact_status"], seen()["mobile_number"]) == ("NOT_ENABLED", None)

    def enable(reviewed: bool):
        return run(
            w.sessions, contacts.update_setting, w.ctx(w.office), school_id=w.school.id,
            guardian_contacts_enabled=True, restrictions_reviewed=reviewed, expected_row_version=0,
        )

    with pytest.raises(InvalidInput):
        enable(False)
    enable(True)
    assert (seen()["contact_status"], seen()["mobile_number"]) == ("AVAILABLE", PHONE)
    viewed = sql(
        w.sessions,
        "SELECT COUNT(*) FROM audit_event WHERE action_code = 'teacher_view.guardian_contacts_viewed'",
    )[0][0]
    assert viewed >= 1

    relationship = sql(
        w.sessions,
        "SELECT id, row_version FROM student_guardian_relationship WHERE student_id = :s",
        s=w.in_a,
    )[0]
    with w.sessions() as s, s.begin():
        rel.set_contact_restriction(
            s, w.ctx(w.office), w.org, w.school.id, w.in_a, relationship.id,
            expected_row_version=relationship.row_version, restriction="WITHHOLD",
            reason="Family request",
        )
    hidden = seen()
    assert (hidden["contact_status"], hidden["mobile_number"], hidden["email"]) == (
        "RESTRICTED", None, None,
    )
    assert staff_view(w.office) == PHONE  # maintains relationships
    reader = w.person(
        "reader",
        make_role(w.sessions, w.tenant, "T_READER", STUDENT_VIEWS),
        w.school,
    )
    assert staff_view(reader) is None
    person_id = sql(
        w.sessions, "SELECT person_id FROM student_guardian_relationship WHERE id = :i",
        i=relationship.id,
    )[0][0]
    assert w.read(rel.get_person, reader, person_id).mobile_number is None

    # A second relationship to the same person must not reveal what the first one withholds,
    # whether that first relationship is still active or has ended.
    with w.sessions() as s, s.begin():
        rel.add_guardian(
            s, w.ctx(w.office), w.org, w.school.id, w.in_a, person_id=person_id, new_person=None,
            relationship_type="LEGAL_GUARDIAN", is_primary=False, started_on=None,
        )

    def every_view():
        items = w.read(views.my_student_guardians, w.teacher, w.in_a)["items"]
        return {(i["contact_status"], i["mobile_number"], i["email"]) for i in items}, len(items)

    assert every_view() == ({("RESTRICTED", None, None)}, 2)
    rows = w.read(rel.list_guardians, reader, w.in_a, as_of=None, include_history=False)
    assert [r[1].mobile_number for r in rows] == [None, None]
    sql(
        w.sessions,
        "UPDATE student_guardian_relationship SET status = 'ENDED', ended_on = started_on,"
        " is_primary = 0 WHERE id = :i",
        i=relationship.id,
    )
    assert every_view() == ({("RESTRICTED", None, None)}, 1)


def test_student_import_and_export_carry_no_guardian_contacts():
    """Import staging has no column for a guardian or a contact, row results carry codes only,
    and the guardian export is names without contacts."""
    contact = ("mobile", "phone", "email", "address")
    fields = [*importer.TARGETS, *ImportRowOut.model_fields]
    fields += [f.name for f in exchange.SCHEMAS[("student.guardian", 1)].fields]
    assert not [name for name in fields if any(word in name for word in contact)]
    assert not [name for name in importer.TARGETS if "guardian" in name]
    assert "data_json" not in ImportRowOut.model_fields


def test_professional_contact_is_separate_from_sign_in(school: School):
    w = school
    teachers = lambda: w.read(views.my_student, w.teacher, w.in_a)["teachers"]  # noqa: E731
    assert [t["work_email"] for t in teachers()] == [None, None]
    run(
        w.sessions, contacts.set_work_contact, w.ctx(), school_id=w.school.id,
        membership_id=w.subject_teacher.membership.id, work_email="maths@school.test",
        work_phone=None,
    )
    assert [t["work_email"] for t in teachers()] == [None, "maths@school.test"]


def test_marks_contract(school: School):
    w = school
    grading = make_role(w.sessions, w.tenant, "T_GRADER", (MARKS,))

    def decide(person, **values):
        request = {
            "permission": MARKS, "organization_id": w.org, "school_id": w.school.id,
            "academic_year_id": w.ac.year, "class_id": w.ac.klass, "section_id": w.ac.a,
            "subject_id": w.ac.maths, "student_id": w.in_a,
        } | values
        with w.sessions() as s, s.begin():
            return marks.can_edit_subject_marks(s, w.ctx(person), **request).reason

    assert decide(w.subject_teacher) == "PERMISSION_REQUIRED"  # assignment without permission
    for person in (w.subject_teacher, w.teacher, w.other_teacher):
        give(w.sessions, w.admin, person, grading, school=w.school)
    assert decide(w.subject_teacher) == "ALLOWED"
    assert decide(w.teacher) == "SUBJECT_ASSIGNMENT_REQUIRED"  # Class Teacher is not enough
    assert decide(w.other_teacher) == "SUBJECT_ASSIGNMENT_REQUIRED"  # permission alone
    assert decide(w.subject_teacher, subject_id=w.ac.french) == "SUBJECT_ASSIGNMENT_REQUIRED"
    assert decide(w.subject_teacher, section_id=w.ac.b) == "SUBJECT_ASSIGNMENT_REQUIRED"
    assert decide(w.subject_teacher, student_id=w.in_b) == "STUDENT_NOT_IN_SUBJECT"
    assert decide(w.subject_teacher, academic_year_id=w.ac.past) == "ACADEMIC_YEAR_NOT_ACTIVE"
    assert decide(w.subject_teacher, school_id=w.other_school.id) != "ALLOWED"


def test_effective_access_reports_record_restrictions(school: School):
    w = school

    def inventory(school_id):
        with w.sessions() as s, s.begin():
            found = override_service.effective_access_inventory(
                s, w.admin, membership_id=w.clerk.membership.id, school_id=school_id
            )
        return found["items"]

    def restricted(school_id):
        return {i["permission_code"] for i in inventory(school_id) if i["record_restricted"]}

    def explain(code):
        with w.sessions() as s, s.begin():
            return override_service.explain_effective_access(
                s, w.admin, membership_id=w.clerk.membership.id,
                permission_code=code, school_id=w.school.id,
            )

    assert restricted(w.school.id) == set()
    row = w.except_(
        w.clerk, effect="DENY", target_kind="STUDENT", academic_year_id=None, class_id=None,
        section_id=None, student_id=w.in_a,
    )
    found = restricted(w.school.id)
    assert "student.view" in found and all(code.startswith("student") for code in found)
    assert restricted(None) == found
    assert restricted(w.other_school.id) == set()
    # The permission decision is unchanged; the restriction is reported beside it.
    one = explain("student.view")
    assert one["allowed"] and one["record_restricted"]
    assert not explain("school.view")["record_restricted"]
    w.revoke(row)
    assert restricted(w.school.id) == set() == restricted(None)


def test_database_refuses_bad_exceptions_and_app_writes(school: School):
    w = school
    row = w.except_(w.teacher)
    bad = (
        "UPDATE staff_record_access SET student_id = 1 WHERE id = :i",
        "UPDATE staff_record_access SET target_kind = 'CLASS' WHERE id = :i",
        "UPDATE staff_record_access SET revoke_reason = 'x' WHERE id = :i",
        "UPDATE staff_record_access SET school_id = :other WHERE id = :i",
        "UPDATE student_guardian_relationship SET contact_restriction = 'WITHHOLD' WHERE id > 0"
        " AND :i > 0",
    )
    for statement in bad:
        with pytest.raises((IntegrityError, OperationalError)):
            sql(w.sessions, statement, i=row["id"], other=w.other_school.id)
    for statement in (
        "UPDATE staff_record_access SET revoke_reason = 'x'",
        "DELETE FROM staff_record_access",
        "UPDATE school_teacher_access_setting SET guardian_contacts_enabled = 1",
        "UPDATE organization_membership SET work_email = 'x@y.test'",
    ):
        with pytest.raises(OperationalError), w.sessions() as s, s.begin():
            s.execute(text(statement))


def test_http_routes(school: School):
    from test_trust_api import _bind_and_issue, _client_for

    w = school

    def client(person, tag):
        made = _client_for(w.sessions)
        made.cookies.set(
            "school_erp_session",
            _bind_and_issue(w.sessions, person.context.actor_user_id, tag),
        )
        return made

    base = f"/api/v1/organizations/{w.org}/schools/{w.school.id}"
    teacher = client(w.teacher, "teach")
    office = client(w.office, "office")
    for path in (
        "my-classes", "my-students", f"my-students/{w.in_a}", f"my-students/{w.in_a}/guardians",
        "academic-history/years", f"academic-history/years/{w.ac.past}/students",
        f"academic-history/years/{w.ac.past}/students/{w.old}",
        f"academic-history/years/{w.ac.past}/teachers",
    ):
        answer = teacher.get(f"{base}/{path}")
        assert answer.status_code == 200, (path, answer.text)
        assert answer.headers["cache-control"] == "no-store"
        assert "9700000000" not in answer.text and "contact_phone" not in answer.text
    assert teacher.get(f"{base}/record-access").status_code == 403
    body = {
        "membership_id": w.teacher.membership.id, "effect": "ALLOW", "target_kind": "SECTION",
        "academic_year_id": w.ac.year, "class_id": w.ac.klass, "section_id": w.ac.b,
        "reason": "Cover",
    }
    made = office.post(f"{base}/record-access", json=body)
    assert made.status_code == 201, made.text
    revoked = office.post(
        f"{base}/record-access/{made.json()['id']}/revoke",
        json={"expected_row_version": made.json()["row_version"], "reason": "Done"},
    )
    assert revoked.status_code == 200, revoked.text
    setting = office.put(
        f"{base}/teacher-access-setting",
        json={"guardian_contacts_enabled": True, "restrictions_reviewed": True, "expected_row_version": 0},
    )
    assert setting.status_code == 200, setting.text
    contact = office.put(
        f"{base}/teaching-staff/{w.teacher.membership.id}/work-contact",
        json={"work_email": "p@school.test"},
    )
    assert contact.status_code == 200, contact.text
    relationship = office.get(f"{base}/students/{w.in_a}/guardians").json()["items"][0]
    restricted = office.put(
        f"{base}/students/{w.in_a}/guardians/{relationship['id']}/contact-restriction",
        json={
            "expected_row_version": relationship["row_version"],
            "contact_restriction": "WITHHOLD", "reason": "Request",
        },
    )
    assert restricted.status_code == 200, restricted.text
    assert restricted.json()["contact_restriction"] == "WITHHOLD"

    # A restricted person is refused School-wide operations outright, with a stable code.
    w.except_(
        w.office, by=w.admin_in_school(), effect="DENY", target_kind="STUDENT",
        academic_year_id=None, class_id=None, section_id=None, student_id=w.in_b,
    )
    for path in ("related-persons", "student-imports", "student-reports"):
        refused = office.get(f"{base}/{path}")
        assert refused.status_code == 403, (path, refused.text)
        assert "RECORD_RESTRICTION_FAIL_CLOSED" in refused.text, (path, refused.text)

