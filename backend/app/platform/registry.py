"""Platform registry: what the platform itself needs to know about its customers.

GROUP-C-PLATFORM-OPERATIONS-001 (Product Owner, 11 December 2026). Platform
Administration reads **platform registry metadata** here (who is registered, under
which name and type, in which lifecycle and onboarding state, which schools belong to
which organization, and the record version a lifecycle change needs). It never reads
private institutional records: no students, guardians, staff, attendance, academic,
fee or uploaded-document data is touched by any query in this module, and tenant
audit history stays with the tenant.

Every function checks an active platform role in the database first
(``require_platform_role``); a tenant membership, a support grant or the route a
browser is on confers nothing here. All reads are bounded and paginated.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.authn.models import ExternalIdentity, PasswordCredential, UserInvitation
from app.authz.models import Role, RoleAssignment, UserAccount
from app.db.columns import UTC_NOW
from app.db.patterns import contains_pattern
from app.errors import InvalidInput, NotFound
from app.organizations.models import (
    ACTIVE,
    INACTIVE,
    LIFECYCLE_STATUSES,
    ONBOARDING_PENDING,
    ONBOARDING_STATUSES,
    ORGANIZATION_TYPES,
    Organization,
    School,
)
from app.platform.models import (
    OWNER,
    SECURITY,
    SUPPORT,
    PlatformOperator,
    PlatformRoleAssignment,
    SupportAccessGrant,
)
from app.platform.service import require_platform_role

MAX_PAGE = 100
REGISTRY_READERS = (OWNER,)
SUPPORT_OVERSIGHT = (OWNER,)
SUPPORT_HOLDERS = (OWNER, SUPPORT, SECURITY)


def _page(limit: int, offset: int) -> None:
    if not 0 < limit <= MAX_PAGE or offset < 0:
        raise InvalidInput(f"limit must be 1 to {MAX_PAGE} and offset not negative.")


def _search(value: str | None) -> str | None:
    if value is None:
        return None
    value = " ".join(value.split())
    if not value:
        return None
    if len(value) > 100:
        raise InvalidInput("search is longer than 100 characters.")
    return value


def _choice(value: str | None, allowed: frozenset[str], field: str) -> str | None:
    if value is None or value == "":
        return None
    value = value.upper()
    if value not in allowed:
        raise InvalidInput(f"{field} must be one of {sorted(allowed)}.")
    return value


# --- Organizations ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OrganizationEntry:
    organization: Organization
    school_count: int


@dataclass(frozen=True, slots=True)
class OrganizationPage:
    items: list[OrganizationEntry]
    total: int
    status_counts: dict[str, int]
    onboarding_pending: int


def _school_counts(session: Session, organization_ids: list[int]) -> dict[int, int]:
    if not organization_ids:
        return {}
    rows = session.execute(
        select(School.organization_id, func.count())
        .where(School.organization_id.in_(organization_ids))
        .group_by(School.organization_id)
    )
    return {organization_id: count for organization_id, count in rows}


@guarded("platform.registry.organization.list")
def list_organizations(
    session: Session,
    context: object,
    *,
    search: str | None = None,
    status: str | None = None,
    organization_type: str | None = None,
    onboarding: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> OrganizationPage:
    require_platform_role(session, context, *REGISTRY_READERS)
    _page(limit, offset)
    search = _search(search)
    status = _choice(status, LIFECYCLE_STATUSES, "status")
    organization_type = _choice(organization_type, ORGANIZATION_TYPES, "organization_type")
    onboarding = _choice(onboarding, ONBOARDING_STATUSES, "onboarding")

    conditions = []
    if search:
        pattern = contains_pattern(search)
        matches = [
            Organization.display_name.like(pattern),
            Organization.legal_name.like(pattern),
        ]
        if search.isdigit() and len(search) <= 18:
            matches.append(Organization.id == int(search))
        conditions.append(or_(*matches))
    if organization_type:
        conditions.append(Organization.organization_type == organization_type)
    # Counts reflect the search and type, before the status filter narrows the list.
    counted = and_(*conditions) if conditions else True
    status_counts = {name: 0 for name in sorted(LIFECYCLE_STATUSES)}
    for name, count in session.execute(
        select(Organization.status, func.count()).where(counted).group_by(Organization.status)
    ):
        status_counts[name] = count
    onboarding_pending = session.scalar(
        select(func.count())
        .select_from(Organization)
        .where(counted, Organization.onboarding_status == ONBOARDING_PENDING)
    )
    if status:
        conditions.append(Organization.status == status)
    if onboarding:
        conditions.append(Organization.onboarding_status == onboarding)
    where = and_(*conditions) if conditions else True
    total = session.scalar(select(func.count()).select_from(Organization).where(where))
    organizations = list(
        session.scalars(
            select(Organization)
            .where(where)
            .order_by(Organization.display_name, Organization.id)
            .limit(limit)
            .offset(offset)
        )
    )
    counts = _school_counts(session, [item.id for item in organizations])
    return OrganizationPage(
        items=[OrganizationEntry(item, counts.get(item.id, 0)) for item in organizations],
        total=total,
        status_counts=status_counts,
        onboarding_pending=onboarding_pending,
    )


@dataclass(frozen=True, slots=True)
class OrganizationDetail:
    organization: Organization
    schools: list[School]
    administrator_state: str  # NONE | INVITED | APPOINTED


def _administrator_state(session: Session, organization_id: int) -> str:
    """Whether the organization's first Super Administrator exists, is invited, or not.

    Reads only the existence of the system role's assignment or of a pending,
    unexpired invitation: no person, address or membership detail.
    """
    role_id = session.scalar(
        select(Role.id).where(Role.organization_id == organization_id, Role.is_system_role)
    )
    if role_id is None:
        return "NONE"
    if session.scalar(
        select(RoleAssignment.id)
        .where(
            RoleAssignment.organization_id == organization_id,
            RoleAssignment.role_id == role_id,
            RoleAssignment.status == ACTIVE,
        )
        .limit(1)
    ):
        return "APPOINTED"
    now = session.scalar(select(UTC_NOW))
    if session.scalar(
        select(UserInvitation.id)
        .where(
            UserInvitation.organization_id == organization_id,
            UserInvitation.role_id == role_id,
            UserInvitation.status == "PENDING",
            UserInvitation.expires_at > now,
        )
        .limit(1)
    ):
        return "INVITED"
    return "NONE"


@guarded("platform.registry.organization.get")
def get_organization(session: Session, context: object, organization_id: int) -> OrganizationDetail:
    require_platform_role(session, context, *REGISTRY_READERS)
    organization = session.get(Organization, organization_id)
    if organization is None:
        raise NotFound("Organization not found.")
    schools = list(
        session.scalars(
            select(School)
            .where(School.organization_id == organization_id)
            .order_by(School.display_name, School.id)
            .limit(MAX_PAGE)
        )
    )
    return OrganizationDetail(organization, schools, _administrator_state(session, organization_id))


# --- Schools ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SchoolEntry:
    school: School
    organization: Organization


@dataclass(frozen=True, slots=True)
class SchoolPage:
    items: list[SchoolEntry]
    total: int
    status_counts: dict[str, int]


@guarded("platform.registry.school.list")
def list_schools(
    session: Session,
    context: object,
    *,
    search: str | None = None,
    status: str | None = None,
    organization_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> SchoolPage:
    require_platform_role(session, context, *REGISTRY_READERS)
    _page(limit, offset)
    search = _search(search)
    status = _choice(status, LIFECYCLE_STATUSES, "status")

    conditions = []
    if search:
        pattern = contains_pattern(search)
        matches = [
            School.display_name.like(pattern),
            School.legal_name.like(pattern),
            School.school_code.like(pattern),
            Organization.display_name.like(pattern),
        ]
        if search.isdigit() and len(search) <= 18:
            matches.append(School.id == int(search))
        conditions.append(or_(*matches))
    if organization_id is not None:
        conditions.append(School.organization_id == organization_id)
    joined = select(School, Organization).join(Organization, Organization.id == School.organization_id)
    counted = and_(*conditions) if conditions else True
    status_counts = {name: 0 for name in sorted(LIFECYCLE_STATUSES)}
    for name, count in session.execute(
        select(School.status, func.count())
        .join(Organization, Organization.id == School.organization_id)
        .where(counted)
        .group_by(School.status)
    ):
        status_counts[name] = count
    if status:
        conditions.append(School.status == status)
    where = and_(*conditions) if conditions else True
    total = session.scalar(
        select(func.count())
        .select_from(School)
        .join(Organization, Organization.id == School.organization_id)
        .where(where)
    )
    rows = session.execute(
        joined.where(where).order_by(School.display_name, School.id).limit(limit).offset(offset)
    ).all()
    return SchoolPage(
        items=[SchoolEntry(school, organization) for school, organization in rows],
        total=total,
        status_counts=status_counts,
    )


@guarded("platform.registry.school.get")
def get_school(session: Session, context: object, school_id: int) -> SchoolEntry:
    require_platform_role(session, context, *REGISTRY_READERS)
    row = session.execute(
        select(School, Organization)
        .join(Organization, Organization.id == School.organization_id)
        .where(School.id == school_id)
    ).first()
    if row is None:
        raise NotFound("School not found.")
    return SchoolEntry(row[0], row[1])


# --- Operators --------------------------------------------------------------------------


def _credentialed(session: Session, user_ids: list[int]) -> set[int]:
    """Operators who can sign in: a password, or an active bound external identity."""
    if not user_ids:
        return set()
    with_password = session.scalars(
        select(PasswordCredential.user_id).where(PasswordCredential.user_id.in_(user_ids))
    )
    with_identity = session.scalars(
        select(ExternalIdentity.user_id).where(
            ExternalIdentity.user_id.in_(user_ids), ExternalIdentity.status == ACTIVE
        )
    )
    return set(with_password) | set(with_identity)


@dataclass(frozen=True, slots=True)
class OperatorEntry:
    user_id: int
    first_name: str | None
    last_name: str | None
    username: str | None
    operator_status: str
    account_status: str
    roles: list[str]
    activation_state: str  # ACTIVE | PENDING_CREDENTIALS | PENDING_EMAIL | INACTIVE
    created_at: datetime


def _activation_state(operator_status: str, account_status: str, has_credentials: bool, email_pending: bool) -> str:
    if operator_status != ACTIVE or account_status != ACTIVE:
        return INACTIVE
    if not has_credentials:
        return "PENDING_CREDENTIALS"
    if email_pending:
        return "PENDING_EMAIL"
    return ACTIVE


@guarded("platform.operator.list")
def list_operators(session: Session, context: object) -> list[OperatorEntry]:
    """Every operator: names, username, status and active roles. No contact or secret."""
    require_platform_role(session, context, OWNER)
    rows = session.execute(
        select(
            PlatformOperator.id,
            PlatformOperator.user_id,
            PlatformOperator.status,
            PlatformOperator.created_at,
            UserAccount.first_name,
            UserAccount.last_name,
            UserAccount.username,
            UserAccount.account_status,
            UserAccount.email_verified_at,
        )
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
        .order_by(PlatformOperator.id)
        .limit(500)
    ).all()
    credentialed = _credentialed(session, [row[1] for row in rows])
    roles: dict[int, list[str]] = {}
    for operator_id, role_code in session.execute(
        select(PlatformRoleAssignment.operator_id, PlatformRoleAssignment.role_code)
        .where(PlatformRoleAssignment.status == ACTIVE)
        .order_by(PlatformRoleAssignment.role_code)
    ):
        roles.setdefault(operator_id, []).append(role_code)
    return [
        OperatorEntry(
            user_id=user_id,
            first_name=first,
            last_name=last,
            username=username,
            operator_status=op_status,
            account_status=account_status,
            roles=roles.get(operator_id, []),
            activation_state=_activation_state(
                op_status, account_status, user_id in credentialed, verified_at is None
            ),
            created_at=created_at,
        )
        for (
            operator_id,
            user_id,
            op_status,
            created_at,
            first,
            last,
            username,
            account_status,
            verified_at,
        ) in rows
    ]


# --- Overview metrics -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PlatformMetrics:
    trusts: int
    standalone_schools: int
    organizations: int
    schools: int
    active_operators: int
    onboarding_pending: int
    operator_activation_pending: int

    @property
    def pending_actions(self) -> int:
        """Exactly: organizations whose onboarding is PENDING, plus active operators whose
        credentials or login-email verification are still outstanding."""
        return self.onboarding_pending + self.operator_activation_pending


@guarded("platform.metrics.get")
def platform_metrics(session: Session, context: object) -> PlatformMetrics:
    require_platform_role(session, context, *REGISTRY_READERS)
    by_type = dict(
        session.execute(
            select(Organization.organization_type, func.count()).group_by(Organization.organization_type)
        ).all()
    )
    onboarding_pending = session.scalar(
        select(func.count()).select_from(Organization).where(Organization.onboarding_status == ONBOARDING_PENDING)
    )
    schools = session.scalar(select(func.count()).select_from(School))
    live = (
        select(PlatformOperator.id)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
        .join(PlatformRoleAssignment, PlatformRoleAssignment.operator_id == PlatformOperator.id)
        .where(
            PlatformOperator.status == ACTIVE,
            UserAccount.account_status == ACTIVE,
            PlatformRoleAssignment.status == ACTIVE,
        )
        .distinct()
        .subquery()
    )
    operators = session.execute(
        select(PlatformOperator.user_id, UserAccount.email_verified_at)
        .join(live, live.c.id == PlatformOperator.id)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
    ).all()
    credentialed = _credentialed(session, [user_id for user_id, _ in operators])
    activation_pending = sum(
        1 for user_id, verified_at in operators if user_id not in credentialed or verified_at is None
    )
    return PlatformMetrics(
        trusts=by_type.get("TRUST", 0),
        standalone_schools=by_type.get("STANDALONE_SCHOOL", 0),
        organizations=sum(by_type.values()),
        schools=schools,
        active_operators=len(operators) - activation_pending,
        onboarding_pending=onboarding_pending,
        operator_activation_pending=activation_pending,
    )


# --- Support grants (platform view) -----------------------------------------------------


@dataclass(frozen=True, slots=True)
class SupportGrantEntry:
    grant: SupportAccessGrant
    organization_name: str
    operator_user_id: int
    operator_username: str | None
    operator_first_name: str | None
    operator_last_name: str | None
    state: str  # SCHEDULED | ACTIVE | EXPIRED | REVOKED


@dataclass(frozen=True, slots=True)
class SupportGrantPage:
    items: list[SupportGrantEntry]
    counts: dict[str, int]
    scope: str  # ALL (Platform Owner oversight) | OWN (grants naming the operator)


def _grant_state(grant: SupportAccessGrant, now: datetime) -> str:
    if grant.status != ACTIVE:
        return "REVOKED"
    if grant.expires_at <= now:
        return "EXPIRED"
    if grant.starts_at > now:
        return "SCHEDULED"
    return ACTIVE


@guarded("platform.support_grant.list")
def list_support_grants(session: Session, context: object, *, limit: int = 100) -> SupportGrantPage:
    """Support grants as the platform sees them: who may act where, until when, and why.

    Grants are given and revoked only by the institution (``app.platform.support``);
    nothing here creates, extends or uses one. A Platform Owner sees every grant for
    oversight; any other operator sees only the grants that name them.
    """
    operator_id = require_platform_role(session, context, *SUPPORT_HOLDERS)
    _page(limit, 0)
    is_owner = (
        session.scalar(
            select(PlatformRoleAssignment.id)
            .where(
                PlatformRoleAssignment.operator_id == operator_id,
                PlatformRoleAssignment.role_code.in_(SUPPORT_OVERSIGHT),
                PlatformRoleAssignment.status == ACTIVE,
            )
            .limit(1)
        )
        is not None
    )
    query = (
        select(SupportAccessGrant, Organization.display_name, PlatformOperator.user_id, UserAccount)
        .join(Organization, Organization.id == SupportAccessGrant.organization_id)
        .join(PlatformOperator, PlatformOperator.id == SupportAccessGrant.operator_id)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
    )
    if not is_owner:
        query = query.where(SupportAccessGrant.operator_id == operator_id)
    now = session.scalar(select(UTC_NOW))
    rows = session.execute(query.order_by(SupportAccessGrant.id.desc()).limit(limit)).all()
    items = [
        SupportGrantEntry(
            grant=grant,
            organization_name=org_name,
            operator_user_id=user_id,
            operator_username=account.username,
            operator_first_name=account.first_name,
            operator_last_name=account.last_name,
            state=_grant_state(grant, now),
        )
        for grant, org_name, user_id, account in rows
    ]
    counts = {"SCHEDULED": 0, ACTIVE: 0, "EXPIRED": 0, "REVOKED": 0}
    for item in items:
        counts[item.state] += 1
    return SupportGrantPage(items=items, counts=counts, scope="ALL" if is_owner else "OWN")

