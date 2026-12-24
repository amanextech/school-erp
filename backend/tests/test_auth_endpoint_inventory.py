"""AUTH-025: the inventory matches the live application; request validation is strict.

No database: everything here is refused before a service runs, or reads the route table.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.auth_endpoint_inventory import ENDPOINTS, PREFIXES
from tests.test_route_security_structural import _routes

DOC = Path(__file__).resolve().parents[2] / "docs" / "AUTHENTICATION-API-SECURITY.md"


def _live() -> dict[str, object]:
    return {
        f"{method} {route.path}": route
        for route in _routes()
        for method in route.methods
        if route.path.startswith(PREFIXES)
    }


def test_every_authentication_endpoint_is_classified_and_nothing_is_stale() -> None:
    live = set(_live())
    assert live - set(ENDPOINTS) == set(), "add new endpoints to tests/auth_endpoint_inventory.py"
    assert set(ENDPOINTS) - live == set()


def test_classification_matches_the_enforced_dependencies() -> None:
    for key, route in _live().items():
        entry = ENDPOINTS[key]
        assert (entry.access == "SESSION") == ("require_authenticated_session" in route.names), key
        assert (entry.csrf == "SESSION") == ("require_csrf" in route.names), key
        assert (entry.turnstile != "NONE") >= any(
            n.startswith("require_turnstile_") for n in route.names
        ), key
        if key.split()[0] != "GET" and entry.access == "SESSION":
            assert entry.csrf == "SESSION", key


def test_the_document_lists_every_endpoint() -> None:
    text = DOC.read_text(encoding="utf-8")
    missing = [k for k in ENDPOINTS if f"`{k.split()[0]} {k.split()[1].removeprefix('/api/v1')}`" not in text]
    assert missing == []


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app(), raise_server_exceptions=False)


def _code(response) -> str:
    body = response.json()
    assert set(body) >= {"code", "message", "correlation_id"}, body
    return body["code"]


def test_oversized_authentication_bodies_are_refused_before_processing(client) -> None:
    response = client.post("/api/v1/auth/login/password", json={"password": "x" * 20_000})
    assert (response.status_code, _code(response)) == (413, "PAYLOAD_TOO_LARGE")


@pytest.mark.parametrize(
    "content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data"]
)
def test_only_json_bodies_are_accepted(client, content_type) -> None:
    response = client.post(
        "/api/v1/auth/login/password",
        content=b"identifier=a",
        headers={"Content-Type": content_type},
    )
    assert (response.status_code, _code(response)) == (415, "UNSUPPORTED_MEDIA_TYPE")


def test_invalid_json_and_wrong_method_are_client_errors(client) -> None:
    broken = client.post(
        "/api/v1/auth/password/forgot",
        content=b"{not json",
        headers={"Content-Type": "application/json"},
    )
    assert 400 <= broken.status_code < 500
    _code(broken)
    wrong = client.delete("/api/v1/auth/password/forgot")
    assert wrong.status_code == 405
    _code(wrong)


def test_unknown_fields_and_over_long_values_are_rejected(client) -> None:
    for body in ({"credential": "c" * 14_000, "next": "/" + "n" * 2100}, {"credential": "c", "extra": 1}):
        response = client.post("/api/v1/auth/callback", json=body)
        assert response.status_code in (422, 503), response.text
        assert "ccc" not in response.text


def test_cross_site_browser_requests_cannot_change_state(client) -> None:
    response = client.post(
        "/api/v1/auth/logout", headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"}
    )
    assert (response.status_code, _code(response)) == (403, "CROSS_SITE_REQUEST")


def test_no_origin_is_granted_credentialed_cross_origin_access(client) -> None:
    preflight = client.options(
        "/api/v1/auth/login/password",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    plain = client.get("/api/v1/auth/login/csrf", headers={"Origin": "https://evil.example"})
    for response in (preflight, plain):
        assert not [h for h in response.headers if h.lower().startswith("access-control-")]
