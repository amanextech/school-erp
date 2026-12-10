"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
import re
import uuid

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.auth import auth_router, configure_auth_rate_limiters, invitations_router
from app.api.organizations import router as organizations_router
from app.api.schemas import ErrorResponse
from app.authn.abuse import (
    InMemorySharedRateLimiterBackend,
    RateLimiterUnavailable,
    SharedRateLimiterBackend,
)
from app.authn.config import (
    is_production_env,
    load_rate_limiter_backend_from_env,
    validate_production_security_config,
)
from app.authn.delivery_capture import build_capture_adapters_from_env
from app.authn.otp import EmailDeliveryError, OtpCooldownError, SmsDeliveryError
from app.authn.proxy import TrustedProxyConfig
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound, ServiceError

_SENSITIVE_INPUT_FIELDS = frozenset(
    {
        "password",
        "current_password",
        "new_password",
        "otp_code",
        "code",
        "token",
        "reset_token",
        "intent_token",
        "secret",
        "csrf_token",
    }
)


def _sanitize_validation_errors(errors: list[dict]) -> list[dict]:
    sanitized: list[dict] = []
    for err in errors:
        loc = [part for part in err.get("loc", ())]
        field_name = str(loc[-1]).lower() if loc else ""
        item = {
            "loc": loc,
            "msg": str(err.get("msg", "Invalid value.")),
            "type": str(err.get("type", "value_error")),
        }
        if field_name in _SENSITIVE_INPUT_FIELDS:
            item["input"] = "[REDACTED]"
        sanitized.append(item)
    return sanitized


logger = logging.getLogger(__name__)

CORRELATION_HEADER = "X-Correlation-ID"
_SAFE_CORRELATION_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def _correlation_id(request: Request) -> str:
    existing = getattr(request.state, "correlation_id", None)
    if existing:
        return existing
    supplied = request.headers.get(CORRELATION_HEADER, "")
    value = supplied if _SAFE_CORRELATION_ID.fullmatch(supplied) else uuid.uuid4().hex
    request.state.correlation_id = value
    return value


def _envelope(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    *,
    details=None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """The single public error shape: ``{code, message, details, correlation_id}``."""
    cid = _correlation_id(request)
    merged = {CORRELATION_HEADER: cid, **(headers or {})}
    return JSONResponse(
        status_code=status_code,
        content={"code": code, "message": message, "details": details, "correlation_id": cid},
        headers=merged,
    )


_HTTP_STATUS_CODES = {
    status.HTTP_400_BAD_REQUEST: "BAD_REQUEST",
    status.HTTP_401_UNAUTHORIZED: "UNAUTHENTICATED",
    status.HTTP_403_FORBIDDEN: "ACCESS_DENIED",
    status.HTTP_404_NOT_FOUND: "NOT_FOUND",
    status.HTTP_405_METHOD_NOT_ALLOWED: "METHOD_NOT_ALLOWED",
    status.HTTP_409_CONFLICT: "CONFLICT",
    status.HTTP_429_TOO_MANY_REQUESTS: "RATE_LIMITED",
    status.HTTP_503_SERVICE_UNAVAILABLE: "SERVICE_UNAVAILABLE",
}


def build_production_app() -> FastAPI:
    """Production/staging entry point: ``uvicorn app.main:app`` selects it automatically.

    The shared rate-limiter backend comes only from explicit configuration
    (``SCHOOL_ERP_RATE_LIMITER_FACTORY=<module>:<callable>``). There is no in-memory
    fallback: with the factory missing, invalid or unreachable, startup fails closed.
    """
    return create_app(rate_limiter_backend=load_rate_limiter_backend_from_env())


def create_app(*, rate_limiter_backend: SharedRateLimiterBackend | None = None) -> FastAPI:
    security_config = validate_production_security_config(
        has_shared_limiter=rate_limiter_backend is not None,
        require_shared_limiter=True,
    )
    effective_backend = rate_limiter_backend
    if effective_backend is None and not is_production_env():
        # Development/test only; strict environments already failed validation above.
        effective_backend = InMemorySharedRateLimiterBackend()

    app = FastAPI(
        title="School Management ERP API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        responses={
            400: {"model": ErrorResponse},
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            429: {"model": ErrorResponse},
            503: {"model": ErrorResponse},
        },
    )
    app.state.security_config = security_config
    app.state.trusted_proxy_config = TrustedProxyConfig.from_env()
    configure_auth_rate_limiters(app, effective_backend)
    capture = build_capture_adapters_from_env()
    if capture is not None:
        # Development/test only (refused elsewhere at startup); nothing is sent externally.
        email_capture, sms_capture, outbox = capture
        app.state.email_delivery_adapter = email_capture
        app.state.sms_delivery_adapter = sms_capture
        app.state.delivery_capture_outbox = outbox
        logger.warning(
            "Capture-only delivery adapters are active: email and SMS are recorded locally "
            "and never delivered. Never enable this outside development or test."
        )

    @app.middleware("http")
    async def _correlation_middleware(request: Request, call_next):
        cid = _correlation_id(request)
        response = await call_next(request)
        response.headers.setdefault(CORRELATION_HEADER, cid)
        return response

    @app.exception_handler(RequestValidationError)
    def _handle_request_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _envelope(
            request,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "VALIDATION_ERROR",
            "Request validation failed.",
            details=_sanitize_validation_errors(list(exc.errors())),
        )

    @app.exception_handler(RateLimiterUnavailable)
    def _handle_rate_limiter_unavailable(
        request: Request, _exc: RateLimiterUnavailable
    ) -> JSONResponse:
        return _envelope(
            request,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "RATE_LIMITER_UNAVAILABLE",
            "Security rate-limiting service is temporarily unavailable.",
            headers={"Cache-Control": "no-store"},
        )

    @app.exception_handler(OtpCooldownError)
    def _handle_otp_cooldown(request: Request, exc: OtpCooldownError) -> JSONResponse:
        return _envelope(
            request,
            status.HTTP_429_TOO_MANY_REQUESTS,
            "OTP_COOLDOWN",
            str(exc),
            details={"retry_after_seconds": exc.retry_after_seconds},
            headers={"Retry-After": str(exc.retry_after_seconds), "Cache-Control": "no-store"},
        )

    @app.exception_handler(SmsDeliveryError)
    @app.exception_handler(EmailDeliveryError)
    def _handle_delivery_error(request: Request, exc: Exception) -> JSONResponse:
        return _envelope(
            request,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "DELIVERY_UNAVAILABLE",
            "Message delivery is temporarily unavailable.",
            headers={"Cache-Control": "no-store"},
        )

    @app.exception_handler(AccessDenied)
    def _handle_access_denied(request: Request, exc: AccessDenied) -> JSONResponse:
        code = (
            exc.reason
            if exc.reason and exc.reason != AccessDenied.default_reason
            else "ACCESS_DENIED"
        )
        message = "Not permitted."
        return _envelope(request, status.HTTP_403_FORBIDDEN, code, message)

    @app.exception_handler(NotFound)
    def _handle_not_found(request: Request, _exc: NotFound) -> JSONResponse:
        return _envelope(request, status.HTTP_404_NOT_FOUND, "NOT_FOUND", "Record not found.")

    @app.exception_handler(InvalidInput)
    def _handle_invalid_input(request: Request, exc: InvalidInput) -> JSONResponse:
        return _envelope(request, status.HTTP_422_UNPROCESSABLE_CONTENT, "INVALID_INPUT", str(exc))

    @app.exception_handler(Conflict)
    def _handle_conflict(request: Request, exc: Conflict) -> JSONResponse:
        return _envelope(request, status.HTTP_409_CONFLICT, "CONFLICT", str(exc))

    @app.exception_handler(ServiceError)
    def _handle_service_error(request: Request, exc: ServiceError) -> JSONResponse:
        # A refusal subtype without a dedicated handler: never a 500, never internals.
        return _envelope(request, status.HTTP_400_BAD_REQUEST, exc.reason or "REFUSED", "Request refused.")

    @app.exception_handler(StarletteHTTPException)
    def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict):
            return _envelope(
                request,
                exc.status_code,
                str(detail.get("code", "HTTP_ERROR")),
                str(detail.get("message", "Request failed.")),
                details=detail.get("details"),
                headers=dict(exc.headers or {}),
            )
        code = _HTTP_STATUS_CODES.get(exc.status_code, "HTTP_ERROR")
        message = {404: "Not found.", 405: "Method not allowed."}.get(
            exc.status_code, str(detail) if isinstance(detail, str) else "Request failed."
        )
        return _envelope(request, exc.status_code, code, message, headers=dict(exc.headers or {}))

    @app.exception_handler(Exception)
    def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        cid = _correlation_id(request)
        # Full diagnostics stay in server logs, keyed by the correlation id; the public
        # body carries no exception text, SQL, parameters or stack trace.
        logger.error(
            "unhandled error correlation_id=%s method=%s path=%s",
            cid,
            request.method,
            request.url.path,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return _envelope(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_ERROR",
            "An unexpected error occurred.",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/v1/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(invitations_router, prefix="/api/v1")
    app.include_router(organizations_router, prefix="/api/v1")
    return app


# ``app.main:app``: strict environments (production/staging) build through the explicit
# shared-limiter configuration; development and tests keep the in-memory limiter.
app = build_production_app() if is_production_env() else create_app()
