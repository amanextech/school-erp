"""Reusable session-based HTTP authentication dependencies.

No authentication bypass is permitted: requests without a valid, active,
non-suspended ``AuthSession`` fail closed with HTTP 401.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextvars import ContextVar

from fastapi import Cookie, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.denials import record_auth_security_event
from app.audit.models import DENIED
from app.authn.account_security import require_fresh_reauth
from app.authn.csrf import CSRF_HEADER_NAME, verify_csrf_token
from app.authn.models import AuthSession
from app.authn.service import lookup_valid_session
from app.db.columns import UTC_NOW
from app.db.session import get_authority_session
from app.db.transaction import service_transaction
from app.errors import AccessDenied
from app.organizations.models import ACTIVE

SESSION_COOKIE_NAME = "school_erp_session"
WORKSPACE_HEADER_NAME = "X-Workspace-Context"
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_current_session_id: ContextVar[int | None] = ContextVar("current_session_id", default=None)
_current_workspace_token: ContextVar[str | None] = ContextVar(
    "current_workspace_token", default=None
)


def current_session_id() -> int | None:
    return _current_session_id.get()


def current_workspace_token() -> str | None:
    return _current_workspace_token.get()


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


async def bind_workspace_context_header(
    auth_session: AuthSession = Depends(require_authenticated_session),
    x_workspace_context: str | None = Header(default=None, alias=WORKSPACE_HEADER_NAME),
) -> AsyncIterator[None]:
    """Bind session id and optional X-Workspace-Context header in the same async Context."""
    reset_sess = _current_session_id.set(auth_session.id)
    reset_ws = _current_workspace_token.set(x_workspace_context)
    try:
        yield
    finally:
        _current_workspace_token.reset(reset_ws)
        _current_session_id.reset(reset_sess)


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




def set_session_cookie(response: Response, token: str, max_age: int) -> None:
    """The one place the session cookie is written (AUTH-024)."""
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        path="/",
        domain=None,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="lax",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        domain=None,
        secure=cookie_secure_enabled(),
        httponly=True,
        samesite="lax",
    )


def require_recent_authentication(
    authority_session: Session, auth_session: AuthSession, message: str
) -> None:
    """AUTH-023 step-up: refuse unless credential proof is at most 15 minutes old (DB clock)."""
    user_id = auth_session.user_id
    try:
        with service_transaction(authority_session):
            now = authority_session.scalar(select(UTC_NOW))
            require_fresh_reauth(authority_session, auth_session, now=now, message=message)
    except AccessDenied as exc:
        record_auth_security_event(
            authority_session,
            action_code="auth.step_up",
            outcome=DENIED,
            reason_code=exc.reason,
            actor_type="USER",
            actor_id=user_id,
            category="AUTH",
        )
        raise
