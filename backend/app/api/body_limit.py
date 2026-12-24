"""Request-body size limits enforced before any body parsing (F-23).

A pure ASGI middleware, outermost in the stack, so it runs before FastAPI parses JSON or
multipart bodies and before any dependency (authentication included) executes:

* a declared ``Content-Length`` above the route's limit is refused with 413 without
  reading a single body byte; an unparseable ``Content-Length`` is refused with 400;
* bodies without ``Content-Length`` (chunked) and bodies longer than they declared are
  counted as they are received; once the count passes the limit (or the declared
  length), receiving stops and the request ends with 413. The multipart parser consumes
  the body incrementally, so nothing beyond the limit is ever buffered or spooled, and
  Starlette closes any spooled part files when parsing is aborted;
* uploads to the multipart routes need a session cookie before the body is read, so an
  anonymous client cannot make the server spool a multi-megabyte body at all.

Authentication and invitation routes are stricter (AUTH-025): a 16 KiB limit, JSON bodies
only (415), and no state-changing request a browser marks as coming from another site
(403, in addition to, never instead of, the CSRF checks).

These are development/verification safeguards sized from the module limits; the final
production upload policy and reverse-proxy limits remain a Product Owner decision (P-8).
"""

from __future__ import annotations

import json
import re
import uuid

from app.bulk_data.service import MAX_IMPORT_BYTES
from app.documents.storage import DEFAULT_MAX_UPLOAD_BYTES

# Allowance for multipart boundaries, part headers and the small text form fields.
MULTIPART_OVERHEAD = 64 * 1024
DEFAULT_BODY_LIMIT = 1024 * 1024  # JSON bodies; the largest declared field is 2,000 chars.
SESSION_COOKIE = "school_erp_session"
AUTH_PREFIXES = ("/api/v1/auth/", "/api/v1/invitations/")
AUTH_BODY_LIMIT = 16 * 1024  # the largest legitimate field is an identity-provider credential

_SCHOOL = r"^/api/v1/organizations/\d+/schools/\d+"
UPLOAD_ROUTES: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(_SCHOOL + r"/documents/?$"), DEFAULT_MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD),
    (re.compile(_SCHOOL + r"/documents/\d+/versions/?$"), DEFAULT_MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD),
    # STUDENT FOUNDATION
    (re.compile(_SCHOOL + r"/students/\d+/documents/?$"), DEFAULT_MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD),
    (
        re.compile(_SCHOOL + r"/students/\d+/documents/\d+/versions/?$"),
        DEFAULT_MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD,
    ),
    (
        re.compile(_SCHOOL + r"/bulk-master-data/import/(preview|execute)/?$"),
        MAX_IMPORT_BYTES + MULTIPART_OVERHEAD,
    ),
)


class _BodyTooLarge(Exception):
    """Raised from ``limited_receive`` when body bytes exceed the route limit."""

    def __init__(self, limit: int) -> None:
        super().__init__(f"Request body exceeds {limit} bytes.")
        self.limit = limit


def limit_for(method: str, path: str) -> tuple[int, bool]:
    """(byte limit, is an upload route) for one request."""
    if method == "POST":
        for pattern, limit in UPLOAD_ROUTES:
            if pattern.match(path):
                return limit, True
    if path.startswith(AUTH_PREFIXES):
        return AUTH_BODY_LIMIT, False
    return DEFAULT_BODY_LIMIT, False


class RequestBodyLimitMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        limit, upload = limit_for(scope["method"], scope["path"])
        headers = {k.lower(): v for k, v in scope.get("headers", [])}
        declared: int | None = None
        raw = headers.get(b"content-length")
        if raw is not None:
            try:
                declared = int(raw)
                if declared < 0:
                    raise ValueError
            except ValueError:
                await _reject(send, 400, "BAD_REQUEST", "Invalid Content-Length header.")
                return
            if declared > limit:
                await _reject(send, 413, "PAYLOAD_TOO_LARGE", f"Request body exceeds {limit} bytes.")
                return
        if scope["path"].startswith(AUTH_PREFIXES):
            if headers.get(b"sec-fetch-site", b"").strip().lower() == b"cross-site":
                await _reject(send, 403, "CROSS_SITE_REQUEST", "Cross-site requests are not accepted.")
                return
            has_body = bool(declared) or b"transfer-encoding" in headers
            media_type = headers.get(b"content-type", b"").split(b";")[0].strip().lower()
            if has_body and media_type != b"application/json":
                await _reject(send, 415, "UNSUPPORTED_MEDIA_TYPE", "Send the request body as application/json.")
                return
        if upload and SESSION_COOKIE.encode() not in headers.get(b"cookie", b""):
            await _reject(send, 401, "UNAUTHENTICATED", "Authentication required.")
            return

        received = 0
        ceiling = limit if declared is None else min(limit, declared)
        started = False
        aborted = False
        sent_413 = False

        async def limited_receive():
            nonlocal received, aborted
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > ceiling:
                    aborted = True
                    raise _BodyTooLarge(ceiling)
            return message

        async def tracking_send(message):
            nonlocal started, sent_413
            if aborted:
                if not started and not sent_413:
                    sent_413 = True
                    started = True
                    await _reject(send, 413, "PAYLOAD_TOO_LARGE", f"Request body exceeds {ceiling} bytes.")
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if not started and not sent_413:
                sent_413 = True
                await _reject(send, 413, "PAYLOAD_TOO_LARGE", f"Request body exceeds {ceiling} bytes.")


async def _reject(send, status: int, code: str, message: str) -> None:
    cid = str(uuid.uuid4())
    body = json.dumps({"code": code, "message": message, "details": None, "correlation_id": cid}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"x-correlation-id", cid.encode()),
                (b"cache-control", b"no-store"),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
