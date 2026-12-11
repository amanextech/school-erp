"""Browser security headers for every FastAPI response (SEC-APP-001).

The API returns JSON only, so its policy is deliberately the strictest possible: no
content may load, the response may not be framed, MIME sniffing is off, no referrer
leaves, and nothing is stored by browsers or shared caches unless a route set its own
``Cache-Control``. HSTS is sent only in strict (HTTPS-only) environments, so local HTTP
development is never pinned to HTTPS.

The web application's own page policy (CSP for HTML, Turnstile origins) lives in
``web/security-headers.mjs``.
"""

from __future__ import annotations

from collections.abc import MutableMapping

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
PERMISSIONS_POLICY = (
    "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), "
    "microphone=(), payment=(), usb=()"
)
# One year, this host only. includeSubDomains/preload are production-domain decisions
# that stay open until a domain is chosen.
HSTS_VALUE = "max-age=31536000"
# Local-development API explorers load their own scripts and styles; they are disabled
# in strict environments (see app.main), and keep their default behaviour here.
_EXPLORER_PATHS = ("/docs", "/redoc")


def apply_security_headers(path: str, headers: MutableMapping[str, str], *, strict: bool) -> None:
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "no-referrer")
    headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
    headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    if not path.startswith(_EXPLORER_PATHS):
        headers.setdefault("Content-Security-Policy", API_CSP)
        # Authenticated JSON must never be stored; routes that already chose a policy keep it.
        headers.setdefault("Cache-Control", "no-store")
    if strict:
        headers.setdefault("Strict-Transport-Security", HSTS_VALUE)
