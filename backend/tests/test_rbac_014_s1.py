"""RBAC-014-R2-S1: teaching assignments (migration 0048)."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from org_support import (
    Sessions,
    give,
    make_person,
    make_role,
    make_tenant,
    race,
    run,
    school_context,
    sql,
)
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError

from app.academics.extended_models import AcademicSubject, CurriculumOffering
from app.academics.models import (
    AcademicClass,
    AcademicSection,
    AcademicYear,
    SchoolAcademicConfig,
)
from app.authz import delegations as del_service
from app.authz import service as authz
from app.authz.access import resolve
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput, NotFound
from app.teaching import service as teaching
from app.teaching.models import StaffTeachingAssignment
from tests.business_date import business_today

pytestmark = pytest.mark.integration

MANAGE = "teaching_assignment.manage"
VIEW = "teaching_assignment.view"


def _academics(sessions, tenant, school, tag: str, *, configured: bool = True):
    """A configured School: class with two sections, two subjects (only one offered),
    a current year, a closed past year and a year without a configuration."""
    org, today = tenant.organization.id, business_today()
    ids = {"organization_id": org, "school_id": school.id}
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        config = SchoolAcademicConfig(
            **ids, config_code=f"CFG{tag}", name="Config", status="ACTIVE",
            effective_from=today - timedelta(days=900),
        )
        s.add(config)
        s.flush()
        klass = AcademicClass(**ids, config_id=config.id, class_code="C7", name="Seven")
        other_class = AcademicClass(**ids, config_id=config.id, class_code="C9", name="Nine")
        maths = AcademicSubject(**ids, subject_code="MATH", name="Mathematics")
        french = AcademicSubject(**ids, subject_code="FREN", name="French")
        s.add_all([klass, other_class, maths, french])
        s.flush()
        a = AcademicSection(**ids, config_id=config.id, class_id=klass.id, section_code="A", name="A")
        b = AcademicSection(**ids, config_id=config.id, class_id=klass.id, section_code="B", name="B")
        offering = CurriculumOffering(
            **ids, config_id=config.id, subject_id=maths.id, class_id=klass.id,
            subject_code_snapshot="MATH", subject_name_snapshot="Mathematics",
        )
        year = AcademicYear(
            **ids, academic_config_id=config.id, year_code="NOW", name="Current", status="ACTIVE",
            starts_on=today - timedelta(days=100), ends_on=today + timedelta(days=200),
        )
        past = AcademicYear(
            **ids, academic_config_id=config.id, year_code="OLD", name="Past", status="CLOSED",
            starts_on=today - timedelta(days=600), ends_on=today - timedelta(days=250),
        )
        bare = AcademicYear(
            **ids, academic_config_id=None, year_code="BARE", name="Unconfigured", status="DRAFT",
            starts_on=today + timedelta(days=300), ends_on=today + timedelta(days=600),
        )
        s.add_all([a, b, offering, year, past, bare])
        s.flush()
        return SimpleNamespace(
            config=config.id, klass=klass.id, other_class=other_class.id, a=a.id, b=b.id,
            maths=maths.id, french=french.id, year=year.id, past=past.id, bare=bare.id,
            past_start=past.starts_on, past_end=past.ends_on, today=today,
        )


def _name(sessions, person, first: str, last: str = "Synthetic"):
    sql(
        sessions,
        "UPDATE user_account SET first_name = :f, last_name = :l WHERE id = :i",
        f=first, l=last, i=person.context.actor_user_id,
    )


class World:
    def __init__(self, sessions, label: str):
        self.sessions = sessions
        self.tenant = make_tenant(sessions, label)
        self.org = self.tenant.organization.id
        self.admin = self.tenant.admin.context
        self.school, self.other_school = self.tenant.schools
        self.ac = _academics(sessions, self.tenant, self.school, "1")
        self.other_ac = _academics(sessions, self.tenant, self.other_school, "2")
        self.teach_role = make_role(sessions, self.tenant, "T_STAFF", ("school.view",))
        # The designated administrator holds manage and nothing about students.
        self.assigner_role = make_role(sessions, self.tenant, "T_ASSIGNER", (MANAGE,))
        self.assigner = self.person("assigner", self.assigner_role, self.school)
        self.teacher = self.person("patel", self.teach_role, self.school)

    def person(self, name, role=None, school=None):
        made = make_person(self.sessions, self.tenant, name)
        _name(self.sessions, made, name.title())
        if role is not None:
            give(self.sessions, self.admin, made, role, school=school)
        return made

    def ctx(self, person=None, school=None):
        person = person or self.assigner
        return school_context(self.org, person.context.actor_user_id, (school or self.school).id)

    def create(self, teacher=None, *, by=None, school=None, **values):
        school = school or self.school
        request = {
            "school_id": school.id,
            "membership_id": (teacher or self.teacher).membership.id,
            "academic_year_id": self.ac.year,
            "responsibility": "CLASS_TEACHER",
            "class_id": self.ac.klass,
            "section_id": self.ac.a,
            "reason": "Timetable for the year",
        } | values
        return run(self.sessions, teaching.create_assignment, by or self.ctx(school=school), **request)

    def subject(self, **values):
        return self.create(responsibility="SUBJECT_TEACHER", subject_id=self.ac.maths, **values)

    def history(self, **values):
        request = {
            "school_id": self.school.id,
            "academic_year_id": self.ac.past,
            "responsibility": "CLASS_TEACHER",
            "class_id": self.ac.klass,
            "section_id": self.ac.a,
            "starts_on": self.ac.past_start,
            "ends_on": self.ac.past_end,
            "reason": "Imported record",
        } | values
        return run(self.sessions, teaching.record_history, self.ctx(), **request)

    def rows(self, membership_id=None):
        with self.sessions() as s, s.begin():
            query = select(StaffTeachingAssignment).order_by(StaffTeachingAssignment.id)
            if membership_id is not None:
                query = query.where(StaffTeachingAssignment.membership_id == membership_id)
            return list(s.scalars(query))


@pytest.fixture
def world(sessions: Sessions) -> World:
    return World(sessions, "Teach")


def test_manage_alone_assigns_and_confers_no_access(world: World):
    with world.sessions() as s, s.begin():
        assigner = resolve(s, world.ctx())
        assert not assigner.allows("student.view", world.school.id)
        before = resolve(s, world.ctx(world.teacher)).schools.get(world.school.id)
    first = world.create()
    second = world.subject()
    assert first["state"] == "CURRENT" and first["teacher_name"] == "Patel Synthetic"
    assert first["staff_active"] is True
    assert second["subject_id"] == world.ac.maths
    with world.sessions() as s, s.begin():
        # The teacher's permissions are exactly what they were.
        assert resolve(s, world.ctx(world.teacher)).schools.get(world.school.id) == before
    # Several teachers may share a section.
    assert world.create(world.person("shah", world.teach_role, world.school))["id"]
    events = world.sessions.kw["info"]["migrator"]
    with events() as s:
        rows = s.execute(
            text(
                "SELECT action_code, school_id, actor_id FROM audit_event "
                "WHERE subject_kind = 'staff_teaching_assignment' ORDER BY id"
            )
        ).all()
    assert [r[0] for r in rows] == ["teaching_assignment.created"] * 3
    assert {r[1] for r in rows} == {world.school.id}
    assert rows[0][2] == world.assigner.context.actor_user_id


def test_who_may_manage(world: World):
    viewer = world.person(
        "viewer", make_role(world.sessions, world.tenant, "T_VIEW", (VIEW,)), world.school
    )
    with pytest.raises(AccessDenied):
        world.create(by=world.ctx(world.teacher))
    with pytest.raises(AccessDenied):
        world.create(by=world.ctx(viewer))
    listing = run(
        world.sessions, teaching.list_assignments, world.ctx(viewer), school_id=world.school.id
    )
    assert listing == ([], 0)
    with pytest.raises(AccessDenied):
        run(world.sessions, teaching.eligible_staff, world.ctx(viewer), school_id=world.school.id)
    with pytest.raises(AccessDenied):
        world.create(teacher=world.assigner)  # self
    staff = run(world.sessions, teaching.eligible_staff, world.ctx(), school_id=world.school.id)
    assert world.assigner.membership.id not in {p["membership_id"] for p in staff}
    assert world.teacher.membership.id in {p["membership_id"] for p in staff}
    # Delegation of the permission is refused, so it cannot be borrowed.
    with pytest.raises(AccessDenied):
        run(
            world.sessions, del_service.grant_delegation, world.admin,
            recipient_membership_id=viewer.membership.id, permission_code=MANAGE,
            scope_type="SCHOOL", school_id=world.school.id, reason="Cover",
            is_continuing=True,
        )
    assert world.rows() == []


def test_school_isolation(world: World):
    # An assigner of one School cannot act at the other.
    with pytest.raises(AccessDenied):
        world.create(
            school=world.other_school,
            academic_year_id=world.other_ac.year,
            class_id=world.other_ac.klass,
            section_id=world.other_ac.a,
        )
    # Staff of the other School only cannot be assigned here.
    elsewhere = world.person("elsewhere", world.teach_role, world.other_school)
    with pytest.raises(NotFound):
        world.create(teacher=elsewhere)
    # A member with no School link at all cannot either.
    with pytest.raises(NotFound):
        world.create(teacher=world.person("unlinked"))
    for wrong in (
        {"academic_year_id": world.other_ac.year},
        {"class_id": world.other_ac.klass, "section_id": None},
        {"section_id": world.other_ac.a},
    ):
        with pytest.raises(NotFound):
            world.create(**wrong)
    foreign = make_tenant(world.sessions, "TeachOther")
    with pytest.raises(AccessDenied):
        run(
            world.sessions, teaching.list_assignments,
            school_context(foreign.organization.id, world.assigner.context.actor_user_id, world.school.id),
            school_id=world.school.id,
        )
    assert world.rows() == []


def test_academic_structure_and_date_rules(world: World):
    today = world.ac.today
    with pytest.raises(NotFound):  # section of another class
        world.create(class_id=world.ac.other_class)
    with pytest.raises(Conflict):  # not offered
        world.create(responsibility="SUBJECT_TEACHER", subject_id=world.ac.french)
    with pytest.raises(Conflict):  # offered to class Seven only
        world.subject(class_id=world.ac.other_class, section_id=None)
    with pytest.raises(InvalidInput):
        world.create(responsibility="SUBJECT_TEACHER")
    with pytest.raises(InvalidInput):
        world.create(subject_id=world.ac.maths)
    with pytest.raises(Conflict):  # no academic configuration
        world.create(academic_year_id=world.ac.bare)
    with pytest.raises(Conflict):  # closed year takes history only
        world.create(academic_year_id=world.ac.past)
    with pytest.raises(InvalidInput):  # outside the year
        world.create(ends_on=today + timedelta(days=500))
    with pytest.raises(InvalidInput):  # already over
        world.create(starts_on=today - timedelta(days=50), ends_on=today - timedelta(days=10))
    with pytest.raises(InvalidInput):  # account name cannot be replaced
        world.create(teacher_name="Somebody Else")
    sql(world.sessions, "UPDATE academic_section SET status = 'INACTIVE' WHERE id = :i", i=world.ac.b)
    with pytest.raises(Conflict):
        world.create(section_id=world.ac.b)
    assert world.rows() == []


def test_name_snapshot_never_uses_sign_in_identifiers_and_is_kept(world: World):
    sql(
        world.sessions,
        "UPDATE user_account SET first_name = NULL, last_name = NULL WHERE id = :i",
        i=world.teacher.context.actor_user_id,
    )
    with pytest.raises(InvalidInput):
        world.create()
    made = world.create(teacher_name="A. Patel")
    _name(world.sessions, world.teacher, "Renamed")
    again = run(
        world.sessions, teaching.get_assignment, world.ctx(),
        school_id=world.school.id, assignment_id=made["id"],
    )
    assert again["teacher_name"] == "A. Patel"


def test_duplicates_and_overlaps(world: World):
    today = world.ac.today
    world.create()
    with pytest.raises(Conflict):
        world.create()
    with pytest.raises(Conflict):  # whole class covers section A
        world.create(section_id=None)
    assert world.create(section_id=world.ac.b)["id"]
    # Back-to-back periods of another responsibility are allowed; touching dates are not.
    world.subject(ends_on=today + timedelta(days=10))
    with pytest.raises(Conflict):
        world.subject(starts_on=today + timedelta(days=10))
    later = world.subject(starts_on=today + timedelta(days=11))
    assert later["state"] == "SCHEDULED"


def test_concurrent_creation_saves_one(world: World):
    outcomes = race([lambda: world.create(), lambda: world.create()])
    assert sorted(outcomes) == ["Conflict", "saved"]
    assert len(world.rows()) == 1


def test_database_refuses_what_the_service_refuses(world: World, authority_engine: Engine):
    world.create()
    copy = (
        "INSERT INTO staff_teaching_assignment (organization_id, school_id, membership_id,"
        " teacher_name_snapshot, academic_year_id, academic_config_id, responsibility, class_id,"
        " section_id, subject_id, starts_on, ends_on, status, reason, created_by_user_id, row_version)"
        " SELECT organization_id, {school}, membership_id, teacher_name_snapshot, academic_year_id,"
        " academic_config_id, {responsibility}, {klass}, {section}, {subject}, starts_on, ends_on,"
        " status, reason, created_by_user_id, 1 FROM staff_teaching_assignment LIMIT 1"
    )
    same = {
        "school": "school_id", "responsibility": "responsibility", "klass": "class_id",
        "section": "section_id", "subject": "subject_id",
    }
    for change in (
        {},  # exact duplicate
        {"school": world.other_school.id},
        {"klass": world.ac.other_class},  # section of another class
        {"section": world.other_ac.a},
        {"responsibility": "'SUBJECT_TEACHER'"},  # subject teacher without subject
        {"subject": world.ac.maths},  # class teacher with subject
    ):
        with pytest.raises((IntegrityError, OperationalError)):
            with authority_engine.begin() as conn:
                conn.execute(text(copy.format(**(same | change))))
    assert len(world.rows()) == 1


def test_application_account_cannot_write_and_nothing_is_deleted(
    world: World, app_engine: Engine, authority_engine: Engine
):
    world.create()
    for engine, statement in (
        (app_engine, "UPDATE staff_teaching_assignment SET status = 'ENDED'"),
        (app_engine, "DELETE FROM staff_teaching_assignment"),
        (authority_engine, "DELETE FROM staff_teaching_assignment"),
        (authority_engine, "UPDATE staff_teaching_assignment SET teacher_name_snapshot = 'X'"),
        (authority_engine, "UPDATE staff_teaching_assignment SET membership_id = NULL"),
    ):
        with pytest.raises(OperationalError):
            with engine.begin() as conn:
                conn.execute(text(statement))


def test_end_and_cancel(world: World):
    today = world.ac.today
    current = world.create()
    future = world.subject(starts_on=today + timedelta(days=30))

    def close(function, made, **over):
        request = {
            "school_id": world.school.id, "assignment_id": made["id"],
            "expected_row_version": made["row_version"], "reason": "Changed duties",
        } | over
        return run(world.sessions, function, world.ctx(), **request)

    with pytest.raises(Conflict):
        close(teaching.cancel_assignment, current)
    with pytest.raises(Conflict):
        close(teaching.end_assignment, future)
    with pytest.raises(ConcurrentUpdate):
        close(teaching.end_assignment, current, expected_row_version=99)
    ended = close(teaching.end_assignment, current)
    assert (ended["state"], ended["ends_on"], ended["end_code"]) == ("ENDED", today, "ADMINISTRATIVE")
    assert close(teaching.cancel_assignment, future)["state"] == "CANCELLED"
    with pytest.raises(Conflict):
        close(teaching.end_assignment, ended)
    # The same responsibility can be recorded again, and the ended row stays.
    assert world.create()["id"] != current["id"]
    assert len(world.rows()) == 3


def test_history_back_entry(world: World):
    named = world.history(teacher_name="Mr. Mehta")
    assert (named["state"], named["end_code"], named["membership_id"]) == ("ENDED", "BACK_ENTRY", None)
    assert named["staff_active"] is False
    assert world.history(teacher_name="Ms. Rao")["id"]
    assert world.history(membership_id=world.teacher.membership.id, section_id=world.ac.b)["id"]
    with pytest.raises(Conflict):
        world.history(teacher_name="Mr. Mehta")
    with pytest.raises(InvalidInput):
        world.history()
    with pytest.raises(InvalidInput):  # not over
        world.history(
            academic_year_id=world.ac.year, teacher_name="Mr. Mehta",
            starts_on=world.ac.today, ends_on=world.ac.today,
        )
    with pytest.raises(AccessDenied):
        world.history(membership_id=world.assigner.membership.id)
    elsewhere = world.person("elsewhere", world.teach_role, world.other_school)
    with pytest.raises(NotFound):
        world.history(membership_id=elsewhere.membership.id)


def test_suspension_keeps_and_removal_ends_assignments(world: World):
    today = world.ac.today
    member = world.teacher.membership
    world.create()
    world.subject(starts_on=today + timedelta(days=30))
    world.history(membership_id=member.id)

    def status(value):
        with world.sessions() as s, s.begin():
            version = s.scalar(
                text("SELECT row_version FROM organization_membership WHERE id = :i"), {"i": member.id}
            )
        run(
            world.sessions, authz.set_membership_status, world.admin,
            membership_id=member.id, status=value, expected_row_version=version,
        )

    status("SUSPENDED")
    listed, _ = run(world.sessions, teaching.list_assignments, world.ctx(), school_id=world.school.id)
    assert len(listed) == 2 and not any(item["staff_active"] for item in listed)
    with pytest.raises(NotFound):
        world.create(section_id=world.ac.b)
    status("ACTIVE")
    status("REVOKED")
    rows = {(r.status, r.end_code) for r in world.rows(member.id)}
    assert rows == {("ENDED", "LEFT_SCHOOL"), ("CANCELLED", "LEFT_SCHOOL"), ("ENDED", "BACK_ENTRY")}
    assert all(r.teacher_name_snapshot == "Patel Synthetic" for r in world.rows(member.id))


def test_school_staff_removal_ends_only_that_school(world: World):
    give(world.sessions, world.admin, world.teacher, world.teach_role, school=world.other_school)
    world.create()
    world.create(
        by=world.admin, school=world.other_school, academic_year_id=world.other_ac.year,
        class_id=world.other_ac.klass, section_id=world.other_ac.a,
    )
    run(
        world.sessions, authz.remove_school_staff, world.admin,
        school_id=world.school.id, membership_id=world.teacher.membership.id,
    )
    by_school = {r.school_id: (r.status, r.end_code) for r in world.rows()}
    assert by_school == {
        world.school.id: ("ENDED", "LEFT_SCHOOL"),
        world.other_school.id: ("ACTIVE", None),
    }
    with pytest.raises(NotFound):
        world.create()


def test_http_routes(world: World):
    from test_trust_api import _bind_and_issue, _client_for

    client = _client_for(world.sessions)
    client.cookies.set(
        "school_erp_session",
        _bind_and_issue(world.sessions, world.assigner.context.actor_user_id, "teach"),
    )
    base = f"/api/v1/organizations/{world.org}/schools/{world.school.id}"
    staff = client.get(f"{base}/teaching-staff")
    assert staff.status_code == 200, staff.text
    assert world.teacher.membership.id in {p["membership_id"] for p in staff.json()["items"]}
    body = {
        "membership_id": world.teacher.membership.id,
        "academic_year_id": world.ac.year,
        "responsibility": "CLASS_TEACHER",
        "class_id": world.ac.klass,
        "section_id": world.ac.a,
        "reason": "Timetable",
    }
    made = client.post(f"{base}/teaching-assignments", json=body)
    assert made.status_code == 201, made.text
    assert client.post(f"{base}/teaching-assignments", json=body).status_code == 409
    item = f"{base}/teaching-assignments/{made.json()['id']}"
    assert client.get(item).json()["teacher_name"] == "Patel Synthetic"
    assert client.get(f"{base}/teaching-assignments").json()["total"] == 1
    ended = client.post(
        f"{item}/end", json={"expected_row_version": made.json()["row_version"], "reason": "Done"}
    )
    assert (ended.status_code, ended.json()["state"]) == (200, "ENDED"), ended.text
    cancel = client.post(f"{item}/cancel", json={"expected_row_version": 99, "reason": "x"})
    assert cancel.status_code == 409
    history = client.post(
        f"{base}/teaching-assignments/history",
        json=body
        | {
            "membership_id": None,
            "teacher_name": "Mr. Mehta",
            "academic_year_id": world.ac.past,
            "starts_on": world.ac.past_start.isoformat(),
            "ends_on": world.ac.past_end.isoformat(),
        },
    )
    assert history.status_code == 201, history.text
    other = f"/api/v1/organizations/{world.org}/schools/{world.other_school.id}/teaching-assignments"
    assert client.get(other).status_code == 403
