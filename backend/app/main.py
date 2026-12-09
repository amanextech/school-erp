"""FastAPI application entrypoint."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.api.auth import auth_router, invitations_router
from app.api.organizations import router as organizations_router
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound


def create_app() -> FastAPI:
    app = FastAPI(
        title="School Management ERP API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
    )

    @app.exception_handler(AccessDenied)
    def _handle_access_denied(_request: Request, _exc: AccessDenied) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"code": "ACCESS_DENIED", "message": "Not permitted.", "details": None},
        )

    @app.exception_handler(NotFound)
    def _handle_not_found(_request: Request, _exc: NotFound) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"code": "NOT_FOUND", "message": "Record not found.", "details": None},
        )

    @app.exception_handler(InvalidInput)
    def _handle_invalid_input(_request: Request, exc: InvalidInput) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"code": "INVALID_INPUT", "message": str(exc), "details": None},
        )

    @app.exception_handler(Conflict)
    def _handle_conflict(_request: Request, exc: Conflict) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"code": "CONFLICT", "message": str(exc), "details": None},
        )

    @app.exception_handler(HTTPException)
    def _handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict):
            content = {
                "code": detail.get("code", "HTTP_ERROR"),
                "message": detail.get("message", "Request failed."),
                "details": detail.get("details"),
            }
        else:
            content = {"code": "HTTP_ERROR", "message": str(detail), "details": None}
        return JSONResponse(status_code=exc.status_code, content=content, headers=exc.headers)

    @app.get("/api/v1/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(invitations_router, prefix="/api/v1")
    app.include_router(organizations_router, prefix="/api/v1")
    return app


app = create_app()
