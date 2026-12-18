"""Standalone-school onboarding (TRUST-014), recoverable by design.

Least privilege splits the work between two database identities: the *authority*
identity creates organizations (and may change their status), the *app* identity creates
schools. They cannot share one transaction, so atomicity is replaced by a durable state
machine whose every step is idempotent:

1. validate everything, writing nothing;
2. authority: the organization, born ``INACTIVE`` with onboarding ``PENDING`` (single
   flight on the unique ``onboarding_key`` derived from the caller's ``Idempotency-Key``);
3. app: the organization's one school (the database allows only one);
4. authority: ``PENDING -> COMPLETE`` and ``INACTIVE -> ACTIVE``, only if that school exists.

A failure anywhere leaves an inactive organization that no tenant operation can reach.
Repeating the same request (same ``Idempotency-Key``) resumes at the first unfinished
step; it never creates a second organization or school.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.authz.context import PlatformContext
from app.errors import AccessDenied, ConcurrentUpdate, Conflict, InvalidInput
from app.organizations import service
from app.organizations.models import Organization, School
from app.organizations.timezones import require_institution_timezone
from app.validation import code_value, text_value


@dataclass(frozen=True)
class StandaloneOnboardingInput:
    legal_name: str
    display_name: str
    timezone: str
    school_code: str
    contact_email: str | None
    contact_phone: str | None
    contact_address: str | None


def validate_standalone_onboarding(
    *,
    legal_name: object,
    display_name: object,
    timezone: object,
    school_code: object,
    contact_email: object = None,
    contact_phone: object = None,
    contact_address: object = None,
) -> StandaloneOnboardingInput:
    """Everything that could be refused later is refused here, before any write."""
    return StandaloneOnboardingInput(
        legal_name=text_value(legal_name, "legal_name", 200),
        display_name=text_value(display_name, "display_name", 160),
        timezone=require_institution_timezone(timezone),
        school_code=code_value(school_code, "school_code", 40),
        contact_email=service._contact("contact_email", contact_email),
        contact_phone=service._contact("contact_phone", contact_phone),
        contact_address=service._contact("contact_address", contact_address),
    )


def onboarding_key(actor_user_id: int, idempotency_key: object) -> str:
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise InvalidInput("The Idempotency-Key header is required for standalone-school onboarding.")
    clean = text_value(idempotency_key, "Idempotency-Key", 120)
    return str(uuid.uuid5(uuid.NAMESPACE_OID, f"standalone.onboard:{actor_user_id}:{clean}"))


def onboard_standalone_school(
    authority_session: Session,
    app_session: Session,
    platform: PlatformContext,
    *,
    idempotency_key: object,
    legal_name: object,
    display_name: object,
    timezone: object,
    school_code: object,
    contact_email: object = None,
    contact_phone: object = None,
    contact_address: object = None,
) -> tuple[Organization, School]:
    if type(platform) is not PlatformContext:
        raise AccessDenied("A platform context is required.")
    # Authorization first, so a caller without authority learns nothing about validation.
    service.authorize_standalone_onboarding(app_session, platform)
    data = validate_standalone_onboarding(
        legal_name=legal_name,
        display_name=display_name,
        timezone=timezone,
        school_code=school_code,
        contact_email=contact_email,
        contact_phone=contact_phone,
        contact_address=contact_address,
    )
    key = onboarding_key(platform.actor_user_id, idempotency_key)

    def begin() -> Organization:
        return service.begin_standalone_onboarding(
            authority_session,
            platform,
            onboarding_key=key,
            legal_name=data.legal_name,
            display_name=data.display_name,
            timezone=data.timezone,
            school_code=data.school_code,
        )

    organization = _settled(begin, plain_conflict_retries=1)
    school = _settled(
        lambda: service.create_standalone_initial_school(
            app_session,
            platform,
            organization_id=organization.id,
            school_code=data.school_code,
            legal_name=data.legal_name,
            display_name=data.display_name,
            contact_email=data.contact_email,
            contact_phone=data.contact_phone,
            contact_address=data.contact_address,
        )
    )
    organization = _settled(
        lambda: service.complete_standalone_onboarding(
            authority_session, platform, organization.id
        )
    )
    return organization, school


_BUSY_ATTEMPTS = 8


def _settled(step, *, plain_conflict_retries: int = 0):
    """Run one idempotent step, riding out the moment a concurrent identical request holds
    the same rows (lock wait, deadlock, or the unique key being won an instant ago).

    Every step is safe to repeat: the same key finds the winner's work and returns it.
    A genuine conflict (different details, an already onboarded school) is raised again
    after at most ``plain_conflict_retries`` repeats.
    """
    plain = 0
    for attempt in range(_BUSY_ATTEMPTS):
        try:
            return step()
        except ConcurrentUpdate:
            if attempt == _BUSY_ATTEMPTS - 1:
                raise
        except Conflict:
            plain += 1
            if plain > plain_conflict_retries:
                raise
        time.sleep(0.05 * (attempt + 1))
    raise AssertionError("unreachable")  # pragma: no cover
