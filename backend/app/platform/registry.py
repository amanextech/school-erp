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

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.orm import Session

from app.audit.denials import guarded
from app.authn.models import ExternalIdentity, PasswordCredential, UserInvitation
from app.authz.access import NOTHING, resolve
from app.authz.context import SupportContext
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


def _sign_in_ready(session: Session, user_ids: list[int]) -> set[int]:
    """Operators who can sign in via any supported method:

    password credential, active external identity, verified email (email OTP),
    or verified mobile (mobile OTP).
    """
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
    with_verified_contact = session.scalars(
        select(UserAccount.id).where(
            UserAccount.id.in_(user_ids),
            or_(UserAccount.verified_email.is_not(None), UserAccount.verified_mobile.is_not(None)),
        )
    )
    return set(with_password) | set(with_identity) | set(with_verified_contact)


@dataclass(frozen=True, slots=True)
class OperatorEntry:
    user_id: int
    first_name: str | None
    last_name: str | None
    username: str | None
    operator_status: str
    account_status: str
    roles: list[str]
    activation_state: str  # ACTIVE | PENDING_CREDENTIALS | PENDING_EMAIL | NO_ROLES | INACTIVE
    created_at: datetime


@dataclass(frozen=True, slots=True)
class OperatorPage:
    items: list[OperatorEntry]
    total: int
    active: int
    pending: int
    inactive: int
    no_roles: int


def _activation_state(
    operator_status: str,
    account_status: str,
    has_active_role: bool,
    sign_in_ready: bool,
    email_pending: bool,
) -> str:
    if operator_status != ACTIVE or account_status != ACTIVE:
        return INACTIVE
    if not has_active_role:
        return "NO_ROLES"
    if not sign_in_ready:
        return "PENDING_CREDENTIALS"
    if email_pending:
        return "PENDING_EMAIL"
    return ACTIVE


@guarded("platform.operator.list")
def list_operators(
    session: Session,
    context: object,
    *,
    limit: int = 50,
    offset: int = 0,
) -> OperatorPage:
    """Paginated operator directory: names, username, status and active roles. No contact or secret."""
    require_platform_role(session, context, OWNER)
    _page(limit, offset)

    has_role = exists(
        select(PlatformRoleAssignment.id).where(
            PlatformRoleAssignment.operator_id == PlatformOperator.id,
            PlatformRoleAssignment.status == ACTIVE,
        )
    )
    has_pwd = exists(
        select(PasswordCredential.user_id).where(PasswordCredential.user_id == UserAccount.id)
    )
    has_ext = exists(
        select(ExternalIdentity.id).where(ExternalIdentity.user_id == UserAccount.id)
    )
    bucket_col = case(
        (or_(PlatformOperator.status != ACTIVE, UserAccount.account_status != ACTIVE), "INACTIVE"),
        (~has_role, "NO_ROLES"),
        (
            or_(
                ~or_(has_pwd, has_ext, UserAccount.verified_email.is_not(None)),
                UserAccount.verified_email.is_(None),
            ),
            "PENDING",
        ),
        else_="ACTIVE",
    )
    state_counts = {"ACTIVE": 0, "PENDING": 0, "INACTIVE": 0, "NO_ROLES": 0}
    for bucket, cnt in session.execute(
        select(bucket_col, func.count())
        .select_from(PlatformOperator)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
        .group_by(bucket_col)
    ).all():
        if bucket in state_counts:
            state_counts[bucket] = int(cnt)
    total = sum(state_counts.values())

    page_rows = session.execute(
        select(
            PlatformOperator.id,
            PlatformOperator.user_id,
            PlatformOperator.status,
            PlatformOperator.created_at,
            UserAccount.first_name,
            UserAccount.last_name,
            UserAccount.username,
            UserAccount.account_status,
            UserAccount.verified_email,
        )
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
        .order_by(PlatformOperator.id)
        .limit(limit)
        .offset(offset)
    ).all()
    page_op_ids = [row[0] for row in page_rows]
    ready_ids = _sign_in_ready(session, [row[1] for row in page_rows])
    roles: dict[int, list[str]] = {}
    if page_op_ids:
        for operator_id, role_code in session.execute(
            select(PlatformRoleAssignment.operator_id, PlatformRoleAssignment.role_code)
            .where(
                PlatformRoleAssignment.operator_id.in_(page_op_ids),
                PlatformRoleAssignment.status == ACTIVE,
            )
            .order_by(PlatformRoleAssignment.role_code)
        ):
            roles.setdefault(operator_id, []).append(role_code)

    items = [
        OperatorEntry(
            user_id=user_id,
            first_name=first,
            last_name=last,
            username=username,
            operator_status=op_status,
            account_status=account_status,
            roles=roles.get(operator_id, []),
            activation_state=_activation_state(
                op_status,
                account_status,
                bool(roles.get(operator_id)),
                user_id in ready_ids,
                verified_email is None,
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
            verified_email,
        ) in page_rows
    ]
    return OperatorPage(
        items=items,
        total=total,
        active=state_counts["ACTIVE"],
        pending=state_counts["PENDING"],
        inactive=state_counts["INACTIVE"],
        no_roles=state_counts["NO_ROLES"],
    )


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
        select(PlatformOperator.user_id, UserAccount.verified_email)
        .join(live, live.c.id == PlatformOperator.id)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
    ).all()
    ready_ids = _sign_in_ready(session, [user_id for user_id, _ in operators])
    activation_pending = sum(
        1 for user_id, verified_email in operators if user_id not in ready_ids or verified_email is None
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
    state: str  # SCHEDULED | ACTIVE | EXPIRED | REVOKED | INEFFECTIVE


@dataclass(frozen=True, slots=True)
class SupportGrantPage:
    items: list[SupportGrantEntry]
    total: int
    counts: dict[str, int]
    scope: str  # ALL (Platform Owner oversight) | OWN (grants naming the operator)


def _grant_state(session: Session, grant: SupportAccessGrant, operator_user_id: int, now: datetime) -> str:
    if grant.status != ACTIVE:
        return "REVOKED"
    if grant.expires_at <= now:
        return "EXPIRED"
    if grant.starts_at > now:
        return "SCHEDULED"
    access = resolve(
        session,
        SupportContext(
            actor_user_id=operator_user_id,
            organization_id=grant.organization_id,
            grant_id=grant.id,
        ),
    )
    if access == NOTHING:
        return "INEFFECTIVE"
    return ACTIVE


SUPPORT_GRANT_FILTER_STATES = frozenset(
    {ACTIVE, "HISTORY", "SCHEDULED", "EXPIRED", "REVOKED", "INEFFECTIVE"}
)


@guarded("platform.support_grant.list")
def list_support_grants(
    session: Session,
    context: object,
    *,
    state: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> SupportGrantPage:
    """Support grants as the platform sees them: who may act where, until when, and why.

    Grants are given and revoked only by the institution (``app.platform.support``);
    nothing here creates, extends or uses one. A Platform Owner sees every grant for
    oversight; any other operator sees only the grants that name them.
    """
    operator_id = require_platform_role(session, context, *SUPPORT_HOLDERS)
    _page(limit, offset)
    clean_state = _choice(state, SUPPORT_GRANT_FILTER_STATES, "state")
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
    scope_filter = True if is_owner else (SupportAccessGrant.operator_id == operator_id)
    now = session.scalar(select(UTC_NOW))

    counts = {"SCHEDULED": 0, ACTIVE: 0, "EXPIRED": 0, "REVOKED": 0, "INEFFECTIVE": 0}
    bucket_col = case(
        (SupportAccessGrant.status != ACTIVE, "REVOKED"),
        (SupportAccessGrant.expires_at <= now, "EXPIRED"),
        (SupportAccessGrant.starts_at > now, "SCHEDULED"),
        else_="IN_WINDOW",
    )
    for bucket, cnt in session.execute(
        select(bucket_col, func.count())
        .select_from(SupportAccessGrant)
        .where(scope_filter)
        .group_by(bucket_col)
    ).all():
        if bucket in counts:
            counts[bucket] = int(cnt)

    in_window = session.execute(
        select(SupportAccessGrant.id, SupportAccessGrant.organization_id, PlatformOperator.user_id)
        .join(PlatformOperator, PlatformOperator.id == SupportAccessGrant.operator_id)
        .where(
            scope_filter,
            SupportAccessGrant.status == ACTIVE,
            SupportAccessGrant.starts_at <= now,
            SupportAccessGrant.expires_at > now,
        )
    ).all()
    in_window_states: dict[int, str] = {}
    effective_ids: list[int] = []
    ineffective_ids: list[int] = []
    for grant_id, org_id, user_id in in_window:
        access = resolve(
            session,
            SupportContext(actor_user_id=user_id, organization_id=org_id, grant_id=grant_id),
        )
        resolved = ACTIVE if access != NOTHING else "INEFFECTIVE"
        in_window_states[grant_id] = resolved
        if resolved == ACTIVE:
            effective_ids.append(grant_id)
        else:
            ineffective_ids.append(grant_id)
    counts[ACTIVE] = len(effective_ids)
    counts["INEFFECTIVE"] = len(ineffective_ids)

    where = [scope_filter]
    if clean_state == ACTIVE:
        where.append(SupportAccessGrant.id.in_(effective_ids) if effective_ids else False)
        total = counts[ACTIVE]
    elif clean_state == "HISTORY":
        if effective_ids:
            where.append(~SupportAccessGrant.id.in_(effective_ids))
        total = sum(counts.values()) - counts[ACTIVE]
    elif clean_state == "REVOKED":
        where.append(SupportAccessGrant.status != ACTIVE)
        total = counts["REVOKED"]
    elif clean_state == "EXPIRED":
        where.extend([SupportAccessGrant.status == ACTIVE, SupportAccessGrant.expires_at <= now])
        total = counts["EXPIRED"]
    elif clean_state == "SCHEDULED":
        where.extend(
            [
                SupportAccessGrant.status == ACTIVE,
                SupportAccessGrant.expires_at > now,
                SupportAccessGrant.starts_at > now,
            ]
        )
        total = counts["SCHEDULED"]
    elif clean_state == "INEFFECTIVE":
        where.append(SupportAccessGrant.id.in_(ineffective_ids) if ineffective_ids else False)
        total = counts["INEFFECTIVE"]
    else:
        total = sum(counts.values())

    query = (
        select(SupportAccessGrant, Organization.display_name, PlatformOperator.user_id, UserAccount)
        .join(Organization, Organization.id == SupportAccessGrant.organization_id)
        .join(PlatformOperator, PlatformOperator.id == SupportAccessGrant.operator_id)
        .join(UserAccount, UserAccount.id == PlatformOperator.user_id)
        .where(*where)
    )
    rows = session.execute(
        query.order_by(SupportAccessGrant.id.desc()).limit(limit).offset(offset)
    ).all()

    def _fast_state(grant: SupportAccessGrant) -> str:
        if grant.status != ACTIVE:
            return "REVOKED"
        if grant.expires_at <= now:
            return "EXPIRED"
        if grant.starts_at > now:
            return "SCHEDULED"
        return in_window_states.get(grant.id, "INEFFECTIVE")

    items = [
        SupportGrantEntry(
            grant=grant,
            organization_name=org_name,
            operator_user_id=user_id,
            operator_username=account.username,
            operator_first_name=account.first_name,
            operator_last_name=account.last_name,
            state=_fast_state(grant),
        )
        for grant, org_name, user_id, account in rows
    ]
    return SupportGrantPage(
        items=items,
        total=total,
        counts=counts,
        scope="ALL" if is_owner else "OWN",
    )


# --- Institutional administrator invitation tracking (PLAT-024) -------------------------

ADMIN_INVITATION_STATUSES = frozenset({"PENDING", "ACCEPTED", "EXPIRED", "REVOKED"})


def mask_email(address: str) -> str:
    """Mask an email address for administrative tracking without exposing raw PII."""
    local, _, domain = address.partition("@")
    if not domain:
        return "***"
    if len(local) <= 1:
        return f"***@{domain}"
    return f"{local[0]}***@{domain}"


@dataclass(frozen=True, slots=True)
class AdminInvitationEntry:
    id: int
    organization_id: int
    purpose: str
    recipient_masked: str
    status: str  # PENDING | ACCEPTED | EXPIRED | REVOKED
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    issuer_user_id: int | None
    issuer_username: str | None
    issuer_first_name: str | None
    issuer_last_name: str | None


@dataclass(frozen=True, slots=True)
class AdminInvitationPage:
    items: list[AdminInvitationEntry]
    total: int
    status_counts: dict[str, int]


def _admin_invitation_status(invitation: UserInvitation, now: datetime) -> str:
    if invitation.status == "ACCEPTED":
        return "ACCEPTED"
    if invitation.status == "REVOKED":
        return "REVOKED"
    if invitation.expires_at <= now:
        return "EXPIRED"
    return "PENDING"


@guarded("platform.organization.administrator_invitations.list")
def list_organization_admin_invitations(
    session: Session,
    context: object,
    organization_id: int,
    *,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> AdminInvitationPage:
    """Read-only first-administrator invitation history for one institution (PLAT-024).

    Excludes Trust-issued and School-issued staff invitations (which carry
    ``invited_by_membership_id``) and never returns token hashes or raw email addresses.
    """
    require_platform_role(session, context, OWNER)
    _page(limit, offset)
    status = _choice(status, ADMIN_INVITATION_STATUSES, "status")
    organization = session.get(Organization, organization_id)
    if organization is None:
        raise NotFound("Organization not found.")

    now = session.scalar(select(UTC_NOW))
    derived_col = case(
        (UserInvitation.status == "ACCEPTED", "ACCEPTED"),
        (UserInvitation.status == "REVOKED", "REVOKED"),
        (UserInvitation.expires_at <= now, "EXPIRED"),
        else_="PENDING",
    )
    base_where = (
        UserInvitation.organization_id == organization_id,
        Role.is_system_role.is_(True),
        UserInvitation.invited_by_user_id.is_not(None),
        UserInvitation.invited_by_membership_id.is_(None),
    )
    status_counts = {name: 0 for name in sorted(ADMIN_INVITATION_STATUSES)}
    for st, cnt in session.execute(
        select(derived_col, func.count())
        .select_from(UserInvitation)
        .join(
            Role,
            and_(
                Role.organization_id == UserInvitation.organization_id,
                Role.id == UserInvitation.role_id,
            ),
        )
        .where(*base_where)
        .group_by(derived_col)
    ).all():
        if st in status_counts:
            status_counts[st] = int(cnt)

    page_query = (
        select(UserInvitation, UserAccount, derived_col.label("derived_status"))
        .join(
            Role,
            and_(
                Role.organization_id == UserInvitation.organization_id,
                Role.id == UserInvitation.role_id,
            ),
        )
        .outerjoin(UserAccount, UserAccount.id == UserInvitation.invited_by_user_id)
        .where(*base_where)
        .order_by(UserInvitation.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if status is not None:
        page_query = page_query.where(derived_col == status)
    page_rows = session.execute(page_query).all()
    total = status_counts[status] if status is not None else sum(status_counts.values())
    items = [
        AdminInvitationEntry(
            id=inv.id,
            organization_id=inv.organization_id,
            purpose="FIRST_ADMINISTRATOR",
            recipient_masked=mask_email(inv.invited_email),
            status=derived,
            created_at=inv.created_at,
            expires_at=inv.expires_at,
            accepted_at=inv.accepted_at,
            revoked_at=inv.revoked_at,
            issuer_user_id=inv.invited_by_user_id,
            issuer_username=issuer.username if issuer else None,
            issuer_first_name=issuer.first_name if issuer else None,
            issuer_last_name=issuer.last_name if issuer else None,
        )
        for inv, issuer, derived in page_rows
    ]
    return AdminInvitationPage(items=items, total=total, status_counts=status_counts)


# --- PLAT-035: Platform requests and approvals overview (read-only) -----------------------


@dataclass(frozen=True, slots=True)
class ApprovalOverviewEntry:
    id: int
    organization_id: int
    organization_name: str
    scope_type: str
    school_id: int | None
    category: str
    requested_action: str
    status: str
    submitted_at: datetime
    expires_at: datetime | None
    completed_at: datetime | None
    pending_seconds: int | None
    correlation_id: str


@dataclass(frozen=True, slots=True)
class ApprovalOverviewPage:
    items: list[ApprovalOverviewEntry]
    total: int
    status_counts: dict[str, int]


@guarded("platform.approvals.overview")
def list_approval_requests_overview(
    session: Session,
    context: object,
    *,
    organization_id: int | None = None,
    category: str | None = None,
    status: str | None = None,
    submitted_from: datetime | None = None,
    submitted_before: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> ApprovalOverviewPage:
    """Read-only cross-institution governance overview of ApprovalRequest metadata.

    Never exposes ``payload_json``, ``reason``, ``decision_remarks``, or actor IDs,
    and grants zero institutional approval/rejection authority.
    """
    from app.approvals.models import APPROVAL_STATUSES, EXPIRED, PENDING, ApprovalRequest
    from app.approvals.service import effective_status

    require_platform_role(session, context, OWNER)
    _page(limit, offset)
    if organization_id is not None and organization_id <= 0:
        raise InvalidInput("organization_id must be positive.")
    if category is not None:
        category = category.strip()
        if not category or len(category) > 64:
            raise InvalidInput("category must be 1 to 64 characters.")
    if status is not None:
        status = status.strip().upper()
        if status not in APPROVAL_STATUSES:
            raise InvalidInput(f"status must be one of {sorted(APPROVAL_STATUSES)}.")
    if (
        submitted_from is not None
        and submitted_before is not None
        and submitted_from >= submitted_before
    ):
        raise InvalidInput("submitted_before must be after submitted_from.")

    now = session.scalar(select(UTC_NOW))
    overdue = and_(
        ApprovalRequest.status == PENDING,
        ApprovalRequest.expires_at.is_not(None),
        ApprovalRequest.expires_at <= now,
    )
    effective_col = case((overdue, EXPIRED), else_=ApprovalRequest.status)

    base_conditions = []
    if organization_id is not None:
        base_conditions.append(ApprovalRequest.organization_id == organization_id)
    if category is not None:
        base_conditions.append(ApprovalRequest.request_type == category)
    if submitted_from is not None:
        base_conditions.append(ApprovalRequest.created_at >= submitted_from)
    if submitted_before is not None:
        base_conditions.append(ApprovalRequest.created_at < submitted_before)

    status_counts = {name: 0 for name in sorted(APPROVAL_STATUSES)}
    counts_q = select(effective_col, func.count()).group_by(effective_col)
    if base_conditions:
        counts_q = counts_q.where(*base_conditions)
    for st, cnt in session.execute(counts_q).all():
        if st in status_counts:
            status_counts[st] = int(cnt)

    page_conditions = list(base_conditions)
    if status == PENDING:
        page_conditions.extend([ApprovalRequest.status == PENDING, ~overdue])
    elif status == EXPIRED:
        page_conditions.append(or_(ApprovalRequest.status == EXPIRED, overdue))
    elif status is not None:
        page_conditions.append(ApprovalRequest.status == status)

    total_q = select(func.count()).select_from(ApprovalRequest)
    if page_conditions:
        total_q = total_q.where(*page_conditions)
    total = int(session.scalar(total_q) or 0)

    q = (
        select(ApprovalRequest, Organization.display_name)
        .join(Organization, Organization.id == ApprovalRequest.organization_id)
        .order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if page_conditions:
        q = q.where(*page_conditions)
    rows = session.execute(q).all()

    items: list[ApprovalOverviewEntry] = []
    for req, org_name in rows:
        eff_status = effective_status(req, now)
        pending_seconds = (
            max(0, int((now - req.created_at).total_seconds()))
            if eff_status == PENDING
            else None
        )
        items.append(
            ApprovalOverviewEntry(
                id=req.id,
                organization_id=req.organization_id,
                organization_name=org_name,
                scope_type=req.scope_type,
                school_id=req.school_id,
                category=req.request_type,
                requested_action=req.requested_action,
                status=eff_status,
                submitted_at=req.created_at,
                expires_at=req.expires_at,
                completed_at=req.decided_at,
                pending_seconds=pending_seconds,
                correlation_id=req.correlation_id,
            )
        )
    return ApprovalOverviewPage(items=items, total=total, status_counts=status_counts)

