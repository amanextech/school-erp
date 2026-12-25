"""Helpers for database tests. All data is synthetic.

People are created and given roles through the real services. Only the choice of
``actor_user_id`` is test input: authentication will supply it in Milestone 1B.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import uuid4
from threading import Barrier, Thread

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.authn import service as authn_service
from app.authz import service as authz
from app.authz.context import AuthContext, PlatformContext, ScopeType
from app.authz.models import OrganizationMembership, Role, UserAccount
from app.organizations import service
from app.organizations.models import Campus, Organization, School
from app.platform import admin, emergency
from app.platform import service as platform_service
from app.platform.models import SECURITY
from tests.business_date import business_today

Sessions = sessionmaker[Session]

# What a school principal might typically hold.
PRINCIPAL_PERMISSIONS = (
    "organization.view",
    "school.view",
    "school.manage",
    "campus.view",
    "membership.view",
    "role.view",
    "role.assign",
)


def platform_of(sessions: Sessions) -> PlatformContext:
    """The bootstrapped Platform Owner of this test."""
    return PlatformContext(actor_user_id=sessions.kw["info"]["platform_owner"])


def tenant_context(organization_id: int, user_id: int) -> AuthContext:
    return AuthContext(
        actor_user_id=user_id, organization_id=organization_id, scope=ScopeType.TENANT
    )


def school_context(organization_id: int, user_id: int, *school_ids: int) -> AuthContext:
    return AuthContext(
        actor_user_id=user_id,
        organization_id=organization_id,
        scope=ScopeType.SCHOOL,
        school_ids=frozenset(school_ids),
    )


def security_operator(sessions: Sessions) -> PlatformContext:
    """A platform operator holding PLATFORM_SECURITY, added by administrative tooling,
    whose login email has been verified (required for platform authority)."""
    operator = run(
        sessions.kw["info"]["migrator"],
        admin.add_operator,
        login_email=f"guard-{uuid4().hex[:8]}@platform.test",
        role_code=SECURITY,
    )
    verify_operator_email(sessions, operator.user_id)
    return PlatformContext(actor_user_id=operator.user_id)


def verify_operator_email(sessions: Sessions, user_id: int) -> None:
    """Record that an operator verified the login email in the app (test arrangement)."""
    sql(sessions, "UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :i", i=user_id)


def suspend_account(
    sessions: Sessions, guard: PlatformContext, organization_id: int, user_id: int, **changes
):
    request = {
        "organization_id": organization_id,
        "user_id": user_id,
        "incident_reference": "INC-0001",
        "reason": "Synthetic: credentials reported stolen",
    } | changes
    return run(sessions, emergency.suspend, guard, **request)


def review(
    sessions: Sessions,
    reviewer: PlatformContext,
    suspension,
    outcome: str = "RELEASE",
    reason: str = "Password reset verified",
):
    return run(
        sessions,
        emergency.review,
        reviewer,
        suspension_id=suspension.id,
        outcome=outcome,
        reason=reason,
    )


def sql(sessions: Sessions, statement: str, **values) -> list:
    """Direct SQL as the migrator, for arranging states no service can produce."""
    with sessions.kw["info"]["migrator"]() as session, session.begin():
        result = session.execute(text(statement), values)
        return result.all() if result.returns_rows else []


def deactivate_account(sessions: Sessions, user_id: int) -> None:
    sql(sessions, "UPDATE user_account SET account_status = 'INACTIVE' WHERE id = :id", id=user_id)


def run(sessions: Sessions, function, *args, **kwargs):
    """Call a service or repository function in its own session, as the database
    account it needs."""
    if getattr(function, "requires_authority", False):
        sessions = sessions.kw["info"].get("authority", sessions)
    with sessions() as session:
        return function(session, *args, **kwargs)


def race(jobs) -> list[str]:
    """Run jobs at the same moment; report "saved" or the exception name for each."""
    barrier = Barrier(len(jobs))
    outcomes: list[str] = []

    def work(job) -> None:
        barrier.wait(10)
        try:
            job()
            outcomes.append("saved")
        except Exception as error:
            outcomes.append(type(error).__name__)

    threads = [start(work, job) for job in jobs]
    for thread in threads:
        thread.join(30)
    return sorted(outcomes)


def start(target, *args) -> Thread:
    thread = Thread(target=target, args=args, daemon=True)
    thread.start()
    return thread


@dataclass
class Person:
    membership: OrganizationMembership
    context: AuthContext

    @property
    def user_id(self) -> int:
        return self.membership.user_id


@dataclass
class Tenant:
    organization: Organization
    admin: Person
    schools: list[School]
    campuses: list[Campus]

    @property
    def context(self) -> AuthContext:
        """The organization's administrator."""
        return self.admin.context


def verified_user(sessions: Sessions, email: str) -> int:
    """An ACTIVE account that has proved ownership of ``email`` (as registration does)."""
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        user = UserAccount(login_email=email, account_status="ACTIVE")
        s.add(user)
        s.flush()
        user_id = user.id
        s.execute(
            text("UPDATE user_account SET email_verified_at = UTC_TIMESTAMP(6) WHERE id = :i"),
            {"i": user_id},
        )
    return user_id


def appoint_admin(sessions: Sessions, organization_id: int, label: str = "admin") -> Person:
    """Appoint the first administrator and have a verified account accept the invitation.

    An appointment alone creates no account and no membership (FOUNDATION-FIX-002).
    """
    email = f"{label}@org{organization_id}.test"
    invitation = run(
        sessions,
        platform_service.appoint_first_administrator,
        platform_of(sessions),
        organization_id=organization_id,
        login_email=email,
    )
    user_id = verified_user(sessions, email)
    _invitation, membership, _assignment = run(
        sessions,
        authn_service.accept_invitation_by_id,
        invitation_id=invitation.id,
        accepting_user_id=user_id,
    )
    return Person(membership, tenant_context(organization_id, membership.user_id))


def make_organization(sessions: Sessions, label: str) -> Organization:
    return run(
        sessions,
        service.create_organization,
        platform_of(sessions),
        legal_name=f"Synthetic Trust {label}",
        display_name=f"Trust {label}",
        timezone="Asia/Kolkata",
    )


def make_tenant(sessions: Sessions, label: str) -> Tenant:
    organization = make_organization(sessions, label)
    admin = appoint_admin(sessions, organization.id)
    try:
        schools = [
            run(
                sessions,
                service.create_school,
                admin.context,
                school_code=f"S{number}",
                legal_name=f"Synthetic School {label}{number}",
                display_name=f"School {label}{number}",
            )
            for number in (1, 2)
        ]
        campuses = [
            run(
                sessions,
                service.create_campus,
                admin.context,
                campus_code=f"C{n}",
                name=f"Site {label}{n}",
            )
            for n in (1, 2)
        ]
    except Exception as error:
        db_info = sql(sessions, "SELECT DATABASE(), CONNECTION_ID(), CURRENT_USER(), UTC_TIMESTAMP(6)")
        roles = sql(
            sessions,
            "SELECT ra.id, ra.status, ra.scope_type, ra.starts_at, ra.ends_at"
            " FROM role_assignment ra WHERE ra.organization_id = :o AND ra.membership_id = :m",
            o=organization.id,
            m=admin.membership.id,
        )
        raise RuntimeError(
            f"make_tenant failed ({type(error).__name__}: {error}) | db_info={db_info!r} roles={roles!r}"
        ) from error
    return Tenant(organization, admin, schools, campuses)


def make_person(sessions: Sessions, tenant: Tenant, name: str) -> Person:
    """A member with no role."""
    membership = run(
        sessions,
        authz.add_member,
        tenant.context,
        login_email=f"{name}@org{tenant.organization.id}.test",
    )
    return Person(membership, tenant_context(tenant.organization.id, membership.user_id))


def make_role(sessions: Sessions, tenant: Tenant, code: str, permissions) -> Role:
    return run(
        sessions,
        authz.create_role,
        tenant.context,
        role_code=code,
        display_name=code.title(),
        permissions=permissions,
    )


def give(sessions: Sessions, giver: AuthContext, person: Person, role: Role, school=None, **dates):
    """``school`` is a School for a school-level assignment, else organization-wide."""
    return run(
        sessions,
        authz.assign_role,
        giver,
        membership_id=person.membership.id,
        role_id=role.id,
        scope=ScopeType.TENANT if school is None else ScopeType.SCHOOL,
        school_id=None if school is None else school.id,
        **dates,
    )


def make_principal(
    sessions: Sessions,
    tenant: Tenant,
    name: str,
    *schools: int,
    permissions=PRINCIPAL_PERMISSIONS,
) -> Person:
    """A member holding a role at the schools given by position."""
    person = make_person(sessions, tenant, name)
    role = make_role(sessions, tenant, f"{name}-role", permissions)
    for index in schools:
        give(sessions, tenant.context, person, role, tenant.schools[index])
    return person


def administrator_role(sessions: Sessions, tenant: Tenant) -> Role:
    from app.authz import repository

    return next(
        r for r in run(sessions, repository.list_roles, tenant.context) if r.is_system_role
    )


def assign(sessions: Sessions, tenant: Tenant, school: int, campus: int, start_: str, end=None):
    """Assign a campus by position, with ISO date strings."""
    return run(
        sessions,
        service.assign_campus,
        tenant.context,
        school_id=tenant.schools[school].id,
        campus_id=tenant.campuses[campus].id,
        starts_on=date.fromisoformat(start_),
        ends_on=date.fromisoformat(end) if end else None,
    )


# ── Arranging configuration history ──────────────────────────────────────────────────────────
# Services refuse backdated authority (D-01, F-13), so history that already "exists" is arranged
# with the migration identity around an ordinary request made as of today.


def activate_as_recorded(sessions: Sessions, client, url: str, table: str, row_id: int, *, json, headers=None):
    """Activate a record whose intended effective_from lies in the past."""
    original = sql(sessions, f"SELECT effective_from FROM {table} WHERE id = :i", i=row_id)[0][0]
    move = f"UPDATE {table} SET effective_from = :d WHERE id = :i"
    if original < business_today():
        sql(sessions, move, d=business_today(), i=row_id)
    response = client.post(url, json=json, headers=headers)
    sql(sessions, move, d=original, i=row_id)
    return response


def create_setting_as_recorded(sessions: Sessions, client, url: str, *, json, headers=None):
    """Create a setting as of today, then give it the past effective_from it is meant to have."""
    response = client.post(url, json={**json, "effective_from": business_today().isoformat()}, headers=headers)
    if response.status_code == 201:
        sql(sessions, "UPDATE school_setting SET effective_from = :d WHERE id = :i",
            d=json["effective_from"], i=response.json()["id"])
    return response


def grant_module_entitlement(
    sessions: Sessions,
    organization_id: int,
    module_code: str = "STUDENT_MANAGEMENT",
    *,
    school_id: int | None = None,
) -> None:
    """Explicit disposable-DB helper granting an active module entitlement for test fixtures.

    Reuses existing platform_operator records or creates one in the disposable DB.
    Never introduces any production bypass or blanket environment exemption.
    """
    from datetime import UTC, datetime, timedelta
    from sqlalchemy import select
    from app.entitlements.models import ModuleCatalogue, OrganizationModuleEntitlement
    from app.platform.models import OWNER, PlatformOperator, PlatformRoleAssignment

    now = datetime.now(UTC)
    with sessions.kw["info"]["migrator"]() as s, s.begin():
        op = s.scalar(select(PlatformOperator).where(PlatformOperator.status == "ACTIVE").limit(1))
        if op is None:
            owner_id = s.scalar(select(UserAccount.id).order_by(UserAccount.id).limit(1))
            op = PlatformOperator(user_id=owner_id, status="ACTIVE")
            s.add(op)
            s.flush()
            s.add(PlatformRoleAssignment(operator_id=op.id, role_code=OWNER, status="ACTIVE"))
        mod_id = s.scalar(select(ModuleCatalogue.id).where(ModuleCatalogue.module_code == module_code))
        s.add(
            OrganizationModuleEntitlement(
                organization_id=organization_id,
                module_id=mod_id,
                scope_type="TENANT" if school_id is None else "SCHOOL",
                school_id=school_id,
                status="ACTIVE",
                starts_at=now - timedelta(minutes=5),
                ends_at=None,
                reason=f"Disposable test fixture entitlement ({module_code})",
                granted_by_operator_id=op.id,
            )
        )
