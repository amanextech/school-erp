"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
import re
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.api.body_limit import RequestBodyLimitMiddleware
from app.audit.denials import LIMITER as SUPPRESSED_EVENTS
from app.audit.denials import record_auth_security_event
from app.audit.models import DENIED
from app.authn import maintenance as auth_maintenance
from app.authn import outbox_worker
from app.authn.config import mobile_otp_enabled
from app.db.session import get_authority_session, get_authority_session_factory
from app.api.auth import auth_router, configure_auth_rate_limiters, invitations_router
from app.api import legal as legal_api
from app.api.account_access import router as account_access_router
from app.api import platform as platform_api
from app.api.academics import router as academics_router
from app.api.academic_planning import router as academic_planning_router
from app.api.extended_academics import router as extended_academics_router
from app.api.facilities import router as facilities_router
from app.api.foundation_ops import router as foundation_ops_router
from app.api.governance import router as governance_router
from app.api.legal_entity import router as legal_entity_router
from app.api.trust_documents import router as trust_documents_router
from app.api.trust_branding import router as trust_branding_router, school_router as trust_branding_school_router
from app.api.trust_templates import router as trust_templates_router, school_router as trust_templates_school_router
from app.api.trust_governance import router as trust_governance_router
from app.api.compliance import school_router as compliance_school_router
from app.api.compliance import trust_router as compliance_trust_router
from app.api.operations import router as operations_router
from app.api.organizations import router as organizations_router
from app.api.rbac_overrides import router as rbac_overrides_router
from app.api.rbac_delegations import router as rbac_delegations_router
from app.api.teaching_assignments import router as teaching_assignments_router
from app.api.teacher_views import router as teacher_views_router
from app.api.entitlements import (
    platform_router as entitlements_platform_router,
    tenant_router as entitlements_tenant_router,
)
from app.api.policies import router as policies_router
from app.api.student_academic_ops import router as student_academic_ops_router  # STUDENT FOUNDATION
from app.api.student_governance import router as student_governance_router  # STUDENT FOUNDATION
from app.api.student_reporting import router as student_reporting_router  # STUDENT FOUNDATION
from app.api.student_lifecycle import router as student_lifecycle_router  # STUDENT FOUNDATION
from app.api.students import router as students_router  # STUDENT FOUNDATION
from app.api.schemas import ErrorResponse
from app.authn.abuse import (
    InMemorySharedRateLimiterBackend,
    RateLimiterUnavailable,
    SharedRateLimiterBackend,
)
from app.authn.config import (
    SecurityConfigurationError,
    is_production_env,
    load_rate_limiter_backend_from_env,
    validate_production_security_config,
)
from app.authn.delivery_capture import build_capture_adapters_from_env
from app.authn.email_graph import GraphEmailDeliveryAdapter, load_graph_config
from app.authn.otp import EmailDeliveryError, OtpCooldownError, SmsDeliveryError
from app.authn.proxy import TrustedProxyConfig
from app.authn.turnstile import TurnstileConfig, Transport, configure_turnstile
from app.authz import clock as authz_clock
from app.legal import activation as legal_activation
from app.security_headers import apply_security_headers
from app.errors import (
    AccessDenied,
    CodedConflict,
    Conflict,
    InvalidInput,
    LegalRequirement,
    NotFound,
    ServiceError,
)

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


# MariaDB client and server codes that mean the server could not be reached or is closing.
_UNAVAILABLE_CODES = frozenset({1040, 1053, 2002, 2003, 2006, 2013})


def _database_unavailable(exc: Exception) -> bool:
    if isinstance(exc, PoolTimeout):
        return True
    if not isinstance(exc, DBAPIError):
        return False
    args = getattr(exc.orig, "args", ())
    return exc.connection_invalidated or bool(args and args[0] in _UNAVAILABLE_CODES)


def build_production_app() -> FastAPI:
    """Production/staging entry point: ``uvicorn app.main:app`` selects it automatically.

    The shared rate-limiter backend comes only from explicit configuration
    (``SCHOOL_ERP_RATE_LIMITER_FACTORY=<module>:<callable>``). There is no in-memory
    fallback: with the factory missing, invalid or unreachable, startup fails closed.
    """
    backend = load_rate_limiter_backend_from_env()
    if is_production_env() and isinstance(backend, InMemorySharedRateLimiterBackend):
        raise SecurityConfigurationError(
            "Refusing to start: a per-process rate limiter is not a shared backend."
        )
    return create_app(rate_limiter_backend=backend)


def create_app(
    *,
    rate_limiter_backend: SharedRateLimiterBackend | None = None,
    turnstile_config: TurnstileConfig | None = None,
    turnstile_transport: Transport | None = None,
) -> FastAPI:
    security_config = validate_production_security_config(
        has_shared_limiter=rate_limiter_backend is not None,
        require_shared_limiter=True,
    )
    effective_backend = rate_limiter_backend
    if effective_backend is None and not is_production_env():
        # Development/test only; strict environments already failed validation above.
        effective_backend = InMemorySharedRateLimiterBackend()

    strict = is_production_env()
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        clock = authz_clock.get_clock()  # refuses an unsafe production configuration
        interval = auth_maintenance.maintenance_interval_seconds()
        auth_maintenance.pii_retention_days()  # an invalid value fails startup, not a later run
        await run_in_threadpool(clock.start)
        stop = (
            auth_maintenance.start_periodic_maintenance(get_authority_session_factory(), interval)
            if interval
            else None
        )
        def adapters():
            sms = getattr(_app.state, "sms_delivery_adapter", None) if mobile_otp_enabled() else None
            return getattr(_app.state, "email_delivery_adapter", None), sms

        # Retries and alerts need a worker wherever mail is live or maintenance is scheduled.
        worker = (
            outbox_worker.start_worker(get_authority_session_factory(), adapters)
            if interval or getattr(_app.state, "live_email", False)
            else None
        )
        try:
            yield
        finally:
            for event in (stop, worker):
                if event is not None:
                    event.set()
            clock.stop()
            await run_in_threadpool(SUPPRESSED_EVENTS.flush, SUPPRESSED_EVENTS.max_pending)

    app = FastAPI(
        lifespan=lifespan,
        title="School Management ERP API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        # SEC-APP-001: the interactive API explorers load third-party scripts and are not
        # needed on shared hosts; they stay available for local development only.
        docs_url=None if strict else "/docs",
        redoc_url=None if strict else "/redoc",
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
    # SEC-BOT-001: validated at startup; strict environments refuse to start unless
    # bot protection is enforced with a real secret and expected hostnames.
    configure_turnstile(app, config=turnstile_config, transport=turnstile_transport)
    # PRIVACY-LEGAL-001-BE: production refuses to start with legal acceptance optional.
    legal_activation.validate_configuration()
    capture = build_capture_adapters_from_env()
    graph_mail = load_graph_config()
    if graph_mail is not None:
        if capture is not None:
            raise SecurityConfigurationError("Capture delivery and live email are both selected.")
        app.state.email_delivery_adapter = GraphEmailDeliveryAdapter(
            graph_mail, limiter=effective_backend
        )
        app.state.live_email = True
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
        apply_security_headers(request.url.path, response.headers, strict=strict)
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

    @app.exception_handler(CodedConflict)
    def _handle_coded_conflict(request: Request, exc: CodedConflict) -> JSONResponse:
        return _envelope(request, status.HTTP_409_CONFLICT, exc.reason or "CONFLICT", str(exc))

    @app.exception_handler(LegalRequirement)
    def _handle_legal_requirement(request: Request, exc: LegalRequirement) -> JSONResponse:
        # PRIVACY-LEGAL-001-BE: a stable code the frontend can act on (refetch, show notice).
        status_code = {
            "LEGAL_PUBLICATION_PENDING": status.HTTP_503_SERVICE_UNAVAILABLE,
            "LEGAL_VERSION_OUTDATED": status.HTTP_409_CONFLICT,
        }.get(exc.reason, status.HTTP_422_UNPROCESSABLE_CONTENT)
        return _envelope(request, status_code, exc.reason, str(exc) or "Legal requirement not met.")

    @app.exception_handler(ServiceError)
    def _handle_service_error(request: Request, exc: ServiceError) -> JSONResponse:
        # A refusal subtype without a dedicated handler: never a 500, never internals.
        return _envelope(request, status.HTTP_400_BAD_REQUEST, exc.reason or "REFUSED", "Request refused.")

    @app.exception_handler(StarletteHTTPException)
    def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            _record_rate_limited(request)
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

    def _record_rate_limited(request: Request) -> None:
        """AUTH-028: refused bursts on authentication routes leave a security event."""
        # The route's own template names the event: bounded action codes, no identifiers.
        requested = request.url.path.removeprefix("/api/v1/")
        if not requested.startswith(("auth/", "invitations/")):
            return
        template = getattr(request.scope.get("route"), "path", "")
        path = template.removeprefix("/api/v1").removeprefix("/")
        if not path.startswith(("auth/", "invitations/")):
            path = f"{requested.split('/', 1)[0]}/unmatched"
        provider = app.dependency_overrides.get(get_authority_session, get_authority_session)
        try:
            generator = provider()
            session = next(generator)
            try:
                record_auth_security_event(
                    session,
                    action_code=f"auth.rate_limited.{path.removeprefix('auth/')}"[:100],
                    outcome=DENIED,
                    reason_code="RATE_LIMITED",
                    category="ABUSE",
                    correlation_id=_correlation_id(request),
                )
            finally:
                generator.close()
        except Exception as error:  # noqa: BLE001 - the refusal stands without the record
            logger.error("a rate limit event could not be recorded: %s", type(error).__name__)

    @app.exception_handler(PoolTimeout)
    @app.exception_handler(DBAPIError)
    def _handle_database_error(request: Request, exc: Exception) -> JSONResponse:
        # AUTH-027: an unreachable database is temporary and retryable. Anything else is a
        # defect and keeps the generic 500 with its server-side diagnostics.
        if not _database_unavailable(exc):
            return _handle_unexpected_error(request, exc)
        logger.error(
            "database unavailable correlation_id=%s path=%s error=%s",
            _correlation_id(request),
            request.url.path,
            type(exc).__name__,
        )
        return _envelope(
            request,
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "SERVICE_UNAVAILABLE",
            "The service is temporarily unavailable. Please try again.",
            headers={"Cache-Control": "no-store"},
        )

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
        response = _envelope(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "INTERNAL_ERROR",
            "An unexpected error occurred.",
            headers={"Cache-Control": "no-store"},
        )
        # Unhandled errors leave through the outermost middleware, past the header hook.
        apply_security_headers(request.url.path, response.headers, strict=strict)
        return response

    # F-23: outermost, so body limits apply before any parsing or dependency runs.
    app.add_middleware(RequestBodyLimitMiddleware)

    @app.get("/api/v1/health", tags=["health"])
    def health() -> dict[str, str]:
        if authz_clock.is_degraded():
            return {"status": "degraded", "authorization_time": "unverified"}
        return {"status": "ok"}

    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(invitations_router, prefix="/api/v1")
    app.include_router(account_access_router, prefix="/api/v1")
    app.include_router(organizations_router, prefix="/api/v1")
    app.include_router(rbac_overrides_router, prefix="/api/v1")
    app.include_router(rbac_delegations_router, prefix="/api/v1")
    app.include_router(teaching_assignments_router, prefix="/api/v1")
    app.include_router(teacher_views_router, prefix="/api/v1")
    app.include_router(entitlements_platform_router, prefix="/api/v1")
    app.include_router(entitlements_tenant_router, prefix="/api/v1")
    app.include_router(academics_router, prefix="/api/v1")
    app.include_router(extended_academics_router, prefix="/api/v1")
    app.include_router(academic_planning_router, prefix="/api/v1")
    app.include_router(facilities_router, prefix="/api/v1")
    app.include_router(foundation_ops_router, prefix="/api/v1")
    app.include_router(policies_router, prefix="/api/v1")
    app.include_router(compliance_school_router, prefix="/api/v1")
    app.include_router(compliance_trust_router, prefix="/api/v1")
    app.include_router(governance_router, prefix="/api/v1")
    app.include_router(legal_entity_router, prefix="/api/v1")
    app.include_router(trust_governance_router, prefix="/api/v1")
    app.include_router(trust_documents_router, prefix="/api/v1")
    app.include_router(trust_branding_router, prefix="/api/v1")
    app.include_router(trust_branding_school_router, prefix="/api/v1")
    app.include_router(trust_templates_router, prefix="/api/v1")
    app.include_router(trust_templates_school_router, prefix="/api/v1")
    app.include_router(operations_router, prefix="/api/v1")
    app.include_router(legal_api.public_router, prefix="/api/v1")
    app.include_router(legal_api.account_router, prefix="/api/v1")
    app.include_router(legal_api.tenant_router, prefix="/api/v1")
    app.include_router(legal_api.platform_router, prefix="/api/v1")
    app.include_router(platform_api.router, prefix="/api/v1")
    # STUDENT FOUNDATION (ASUS workstream; keep this block together for integration)
    # Declared first: "/students/search" must not be read as a student id.
    app.include_router(student_academic_ops_router, prefix="/api/v1")
    app.include_router(student_lifecycle_router, prefix="/api/v1")
    app.include_router(student_governance_router, prefix="/api/v1")
    app.include_router(student_reporting_router, prefix="/api/v1")
    app.include_router(students_router, prefix="/api/v1")
    return app


# ``app.main:app``: strict environments (production/staging) build through the explicit
# shared-limiter configuration; development and tests keep the in-memory limiter.
app = build_production_app() if is_production_env() else create_app()
