"""When registration requires legal acknowledgement (PRIVACY-LEGAL-001-BE §9.1).

Two environment settings and the published data together give four states, reported
by ``GET /api/v1/legal/registration-requirements``:

``BACKEND_CAPABILITY_AVAILABLE``
    The APIs work and record what is submitted; nothing is required yet. Every
    published required document is in place and the frontend says it is integrated,
    so enforcement can be switched on.
``FRONTEND_INTEGRATION_PENDING``
    ``SCHOOL_ERP_LEGAL_FRONTEND_INTEGRATED`` is not ``1``: the registration screens do
    not yet show the notices.
``LEGAL_PUBLICATION_PENDING``
    A required document has no effective published version.
``ENFORCEMENT_ENABLED``
    ``SCHOOL_ERP_LEGAL_ACCEPTANCE=enforce``: every new account must acknowledge or
    accept the current versions, before contact data is collected. With a document
    unpublished, registration fails closed (503 ``LEGAL_PUBLICATION_PENDING``).

``SCHOOL_ERP_LEGAL_ACCEPTANCE`` is ``optional`` or ``enforce``. Unset means ``enforce``
in production and ``optional`` elsewhere. Production refuses to start with
``optional``: it can never bypass the notices silently.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from app.authn.config import SecurityConfigurationError, current_environment

OPTIONAL = "optional"
ENFORCE = "enforce"

CAPABILITY_AVAILABLE = "BACKEND_CAPABILITY_AVAILABLE"
FRONTEND_PENDING = "FRONTEND_INTEGRATION_PENDING"
PUBLICATION_PENDING = "LEGAL_PUBLICATION_PENDING"
ENFORCEMENT_ENABLED = "ENFORCEMENT_ENABLED"


def acceptance_mode(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    raw = env.get("SCHOOL_ERP_LEGAL_ACCEPTANCE", "").strip().lower()
    production = (env.get("SCHOOL_ERP_ENV", "").strip().lower() or "development") == "production"
    if not raw:
        return ENFORCE if production else OPTIONAL
    if raw not in (OPTIONAL, ENFORCE):
        raise SecurityConfigurationError(
            "SCHOOL_ERP_LEGAL_ACCEPTANCE must be 'optional' or 'enforce'."
        )
    return raw


def frontend_integrated(env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return env.get("SCHOOL_ERP_LEGAL_FRONTEND_INTEGRATED", "").strip() == "1"


def enforced(env: Mapping[str, str] | None = None) -> bool:
    return acceptance_mode(env) == ENFORCE


def validate_configuration(env: Mapping[str, str] | None = None) -> str:
    """Startup check. Production may not run with legal acceptance optional."""
    mode = acceptance_mode(env)
    environment = (
        current_environment()
        if env is None
        else (env.get("SCHOOL_ERP_ENV", "").strip().lower() or "development")
    )
    if environment == "production" and mode != ENFORCE:
        raise SecurityConfigurationError(
            "Production requires SCHOOL_ERP_LEGAL_ACCEPTANCE=enforce: legal notices may not"
            " be bypassed."
        )
    return mode


def activation_state(*, published: bool, env: Mapping[str, str] | None = None) -> str:
    if enforced(env):
        return ENFORCEMENT_ENABLED
    if not frontend_integrated(env):
        return FRONTEND_PENDING
    if not published:
        return PUBLICATION_PENDING
    return CAPABILITY_AVAILABLE
