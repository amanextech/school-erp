"""Reusable session-based HTTP authentication dependencies.

No authentication bypass is permitted: requests without a valid, active,
non-suspended ``AuthSession`` fail closed with HTTP 401.
"""

from __future__ import annotations

import os

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.denials import record_auth_security_event
from app.audit.models import DENIED
from app.authn.csrf import CSRF_HEADER_NAME, verify_csrf_token
from app.authn.models import AuthSession
from app.authn.service import lookup_valid_session
from app.db.columns import UTC_NOW
from app.db.session import get_authority_session
from app.organizations.models import ACTIVE

SESSION_COOKIE_NAME = "school_erp_session"
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def cookie_secure_enabled() -> bool:
    """Production defaults to Secure=True; local HTTP dev must opt in explicitly."""
    return os.environ.get("SCHOOL_ERP_COOKIE_SECURE", "true").strip().lower() != "false"


def _extract_token(
    cookie_token: str | None,
    authorization: str | None,
) -> str | None:
    if cookie_token:
        return cookie_token
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if token:
            return token
    return None


def require_session_token(
    school_erp_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    authorization: str | None = Header(default=None),
) -> str:
    """Fail closed with HTTP 401 before opening any database session."""
    token = _extract_token(school_erp_session, authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHENTICATED", "message": "Authentication is required."},
        )
    return token


def require_authenticated_session(
    token: str = Depends(require_session_token),
    authority_session: Session = Depends(get_authority_session),
) -> AuthSession:
    """Validate the caller's session token against MariaDB and fail closed."""
    valid = lookup_valid_session(authority_session, token)
    if valid is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHENTICATED", "message": "Authentication is required."},
        )
    return valid


def require_csrf(
    request: Request,
    school_erp_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    x_csrf_token: str | None = Header(default=None, alias=CSRF_HEADER_NAME),
    auth_session: AuthSession = Depends(require_authenticated_session),
) -> None:
    """Enforce session-bound CSRF token on cookie-authenticated unsafe requests."""
    if request.method not in _UNSAFE_METHODS:
        return
    if not school_erp_session:
        return
    if not verify_csrf_token(x_csrf_token, auth_session.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "CSRF_INVALID", "message": "Invalid or missing CSRF token."},
        )


