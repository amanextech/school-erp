"""Campus and school-campus assignment operations for authenticated tenant users."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.authz.context import AuthContext
from app.db.columns import UTC_NOW
from app.errors import AccessDenied, InvalidInput, NotFound
from app.organizations import repository, service
from app.organizations._guards import require_active_tenant_user
from app.organizations.models import (
    ACTIVE,
    ASSIGNMENT_STATUSES,
    LIFECYCLE_STATUSES,
    Campus,
    CampusAdministrator,
    Organization,
    School,
    SchoolCampusAssignment,
)
from app.organizations.timezones import local_date_for_timezone

ASSIGNMENT_TIMEFRAMES = frozenset({"CURRENT", "FUTURE", "HISTORICAL", "ALL"})


def _context(
    session: Session, user_id: int, organization_id: int, action: str, correlation_id: str | None
) -> AuthContext:
    return require_active_tenant_user(
        session,
        user_id,
        organization_id,
        action_code=action,
        platform_message="Platform operators use a support grant, not campus administration.",
        correlation_id=correlation_id,
    )


def list_campuses_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    status: str | None = None,
    limit: int = 20,
    offset: int = 0,
    correlation_id: str | None = None,
) -> tuple[list[Campus], int]:
    if status is not None and status not in LIFECYCLE_STATUSES:
        raise InvalidInput("status must be ACTIVE or INACTIVE.")
    ctx = _context(session, user_id, organization_id, "campus.list", correlation_id)
    with session.begin():
        access = repository._access(session, ctx, "campus.view")
        query = repository._campuses(access, organization_id)
        if status is not None:
            query = query.where(Campus.status == status)
        total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = session.scalars(
            query.order_by(Campus.name, Campus.id).limit(limit).offset(offset)
        ).all()
        return list(rows), total


def get_campus_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    campus_id: int,
    *,
    correlation_id: str | None = None,
) -> Campus:
    ctx = _context(session, user_id, organization_id, "campus.get", correlation_id)
    return repository.get_campus(session, ctx, campus_id)


def create_campus_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    name: str,
    campus_code: str | None = None,
    address: dict[str, Any] | None = None,
    school_id: int | None = None,
    starts_on: date | None = None,
    ends_on: date | None = None,
    correlation_id: str | None = None,
) -> Campus:
    ctx = _context(session, user_id, organization_id, "campus.create", correlation_id)
    if session.in_transaction():
        session.rollback()
    return service.create_campus(
        session,
        ctx,
        name=name,
        campus_code=campus_code,
        address=address,
        school_id=school_id,
        starts_on=starts_on,
        ends_on=ends_on,
    )


def update_campus_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    campus_id: int,
    *,
    expected_row_version: int,
    campus_code: str | None = None,
    name: str | None = None,
    address: dict[str, Any] | None = None,
    status: str | None = None,
    fields_set: set[str] | None = None,
    correlation_id: str | None = None,
) -> Campus:
    ctx = _context(session, user_id, organization_id, "campus.update", correlation_id)
    if session.in_transaction():
        session.rollback()
    provided = fields_set or set()
    kwargs: dict[str, Any] = {"expected_row_version": expected_row_version}
    if "campus_code" in provided:
        kwargs["campus_code"] = campus_code
    if "name" in provided:
        kwargs["name"] = name
    if "address" in provided:
        kwargs["address"] = address
    if "status" in provided:
        kwargs["status"] = status
    return service.update_campus(session, ctx, campus_id, **kwargs)


def list_assignments_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    school_id: int | None = None,
    campus_id: int | None = None,
    status: str | None = None,
    timeframe: str | None = None,
    as_of: date | None = None,
    limit: int = 20,
    offset: int = 0,
    correlation_id: str | None = None,
) -> tuple[list[SchoolCampusAssignment], int]:
    if status is not None and status not in ASSIGNMENT_STATUSES:
        raise InvalidInput("status must be ACTIVE or CANCELLED.")
    if timeframe is not None and timeframe not in ASSIGNMENT_TIMEFRAMES:
        raise InvalidInput("timeframe must be CURRENT, FUTURE, HISTORICAL, or ALL.")
    effective_timeframe = timeframe
    if as_of is not None and effective_timeframe is None:
        effective_timeframe = "CURRENT"

    ctx = _context(
        session, user_id, organization_id, "school_campus_assignment.list", correlation_id
    )
    with session.begin():
        access = repository._access(session, ctx, "campus.view")
        if school_id is not None:
            if not access.allows("campus.view", school_id):
                raise AccessDenied("Not permitted.")
            school_exists = session.scalar(
                select(School.id).where(
                    School.organization_id == organization_id, School.id == school_id
                )
            )
            if school_exists is None:
                raise NotFound("School not found.")

        model = SchoolCampusAssignment
        query = select(model).where(model.organization_id == organization_id)
        query = access.apply_school_filter(query, model.school_id, "campus.view")
        if school_id is not None:
            query = query.where(model.school_id == school_id)
        if campus_id is not None:
            query = query.where(model.campus_id == campus_id)
        if status is not None:
            query = query.where(model.status == status)

        if effective_timeframe in {"CURRENT", "FUTURE", "HISTORICAL"}:
            if as_of is not None:
                target_date: Any = as_of
            else:
                org_tz = session.scalar(
                    select(Organization.timezone).where(Organization.id == organization_id)
                )
                if as_of is not None:
                    target_date = as_of
                else:
                    now_utc = session.scalar(select(UTC_NOW))
                    if school_id is not None:
                        school_tz = session.scalar(
                            select(School.timezone).where(
                                School.organization_id == organization_id, School.id == school_id
                            )
                        )
                        effective_tz = school_tz or org_tz
                        target_date = (
                            local_date_for_timezone(effective_tz, at=now_utc)
                            if effective_tz
                            else now_utc.date()
                        )
                    else:
                        school_rows = session.execute(
                            select(School.id, School.timezone).where(
                                School.organization_id == organization_id
                            )
                        ).all()
                        if school_rows:
                            target_date = case(
                                {
                                    sid: local_date_for_timezone(stz or org_tz, at=now_utc)
                                    for sid, stz in school_rows
                                    if (stz or org_tz) is not None
                                },
                                value=model.school_id,
                                else_=(
                                    local_date_for_timezone(org_tz, at=now_utc)
                                    if org_tz
                                    else now_utc.date()
                                ),
                            )
                        else:
                            target_date = (
                                local_date_for_timezone(org_tz, at=now_utc)
                                if org_tz
                                else now_utc.date()
                            )
            query = query.where(model.status == ACTIVE)
            if effective_timeframe == "CURRENT":
                query = query.where(
                    model.starts_on <= target_date,
                    (model.ends_on.is_(None) | (model.ends_on > target_date)),
                )
            elif effective_timeframe == "FUTURE":
                query = query.where(model.starts_on > target_date)
            else:
                query = query.where(model.ends_on.is_not(None), model.ends_on <= target_date)

        rows = [
            r
            for r in session.scalars(query.order_by(model.starts_on, model.id)).all()
            if access.allows_resource("campus.view", r.school_id, "CAMPUS", r.campus_id)
        ]
        total = len(rows)
        return rows[offset : offset + limit], total


def get_assignment_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    assignment_id: int,
    *,
    correlation_id: str | None = None,
) -> SchoolCampusAssignment:
    ctx = _context(
        session, user_id, organization_id, "school_campus_assignment.get", correlation_id
    )
    with session.begin():
        access = repository._access(session, ctx, "campus.view")
        model = SchoolCampusAssignment
        query = select(model).where(
            model.organization_id == organization_id,
            model.id == assignment_id,
        )
        schools = access.school_filter("campus.view")
        if schools is not None:
            query = query.where(model.school_id.in_(schools))
        found = session.scalar(query)
        if found is None:
            raise NotFound("SchoolCampusAssignment not found.")
        access.require_resource("campus.view", found.school_id, "CAMPUS", found.campus_id)
        return found


def assign_campus_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    school_id: int,
    campus_id: int,
    starts_on: date,
    ends_on: date | None = None,
    correlation_id: str | None = None,
) -> SchoolCampusAssignment:
    ctx = _context(
        session, user_id, organization_id, "school_campus_assignment.create", correlation_id
    )
    if session.in_transaction():
        session.rollback()
    return service.assign_campus(
        session,
        ctx,
        school_id=school_id,
        campus_id=campus_id,
        starts_on=starts_on,
        ends_on=ends_on,
    )


def end_assignment_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    school_id: int,
    assignment_id: int,
    ends_on: date,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> SchoolCampusAssignment:
    ctx = _context(
        session, user_id, organization_id, "school_campus_assignment.end", correlation_id
    )
    if session.in_transaction():
        session.rollback()
    return service.end_assignment(
        session,
        ctx,
        school_id=school_id,
        assignment_id=assignment_id,
        ends_on=ends_on,
        expected_row_version=expected_row_version,
    )


def cancel_assignment_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    *,
    school_id: int,
    assignment_id: int,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> SchoolCampusAssignment:
    ctx = _context(
        session, user_id, organization_id, "school_campus_assignment.cancel", correlation_id
    )
    if session.in_transaction():
        session.rollback()
    return service.cancel_assignment(
        session,
        ctx,
        school_id=school_id,
        assignment_id=assignment_id,
        expected_row_version=expected_row_version,
    )


def list_campus_administrators_for_user(
    session: Session,
    user_id: int,
    organization_id: int,
    campus_id: int,
    *,
    correlation_id: str | None = None,
) -> list[CampusAdministrator]:
    ctx = _context(session, user_id, organization_id, "campus_administrator.list", correlation_id)
    with session.begin():
        access = repository._access(session, ctx, "campus.view")
        if not (access.allows("campus.manage") or access.allows("campus.manage_shared")):
            raise AccessDenied("Not permitted: campus.manage or campus.manage_shared.")
        visible = session.scalar(
            repository._campuses(access, organization_id).where(Campus.id == campus_id)
        )
        if visible is None:
            raise NotFound("Campus not found.")
        return list(
            session.scalars(
                select(CampusAdministrator)
                .where(
                    CampusAdministrator.organization_id == organization_id,
                    CampusAdministrator.campus_id == campus_id,
                )
                .order_by(CampusAdministrator.id)
            )
        )


def grant_campus_administrator_for_user(
    authority_session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    campus_id: int,
    membership_id: int,
    correlation_id: str | None = None,
) -> CampusAdministrator:
    ctx = _context(
        authority_session,
        actor_user_id,
        organization_id,
        "campus_administrator.grant",
        correlation_id,
    )
    if authority_session.in_transaction():
        authority_session.rollback()
    return service.grant_campus_administrator(
        authority_session,
        ctx,
        campus_id=campus_id,
        membership_id=membership_id,
    )


def revoke_campus_administrator_for_user(
    authority_session: Session,
    *,
    actor_user_id: int,
    organization_id: int,
    campus_id: int,
    admin_id: int,
    expected_row_version: int,
    correlation_id: str | None = None,
) -> CampusAdministrator:
    ctx = _context(
        authority_session,
        actor_user_id,
        organization_id,
        "campus_administrator.revoke",
        correlation_id,
    )
    if authority_session.in_transaction():
        authority_session.rollback()
    return service.revoke_campus_administrator(
        authority_session,
        ctx,
        campus_id=campus_id,
        admin_id=admin_id,
        expected_row_version=expected_row_version,
    )
