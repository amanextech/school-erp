"""Unit tests for FastAPI app registration, health, and fail-closed auth dependency."""

from fastapi.testclient import TestClient

from app.authn.csrf import issue_csrf_token, verify_csrf_token
from app.main import create_app


def test_health_and_openapi_routes() -> None:
    client = TestClient(create_app())
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    openapi = client.get("/api/v1/openapi.json").json()
    assert "/api/v1/organizations" in openapi["paths"]
    assert "/api/v1/organizations/{organization_id}" in openapi["paths"]
    assert "patch" in openapi["paths"]["/api/v1/organizations/{organization_id}"]
    assert "post" in openapi["paths"]["/api/v1/organizations/{organization_id}/deactivate"]
    assert "post" in openapi["paths"]["/api/v1/organizations/{organization_id}/activate"]
    assert "get" in openapi["paths"]["/api/v1/organizations/{organization_id}/super-admins"]
    assert "post" in openapi["paths"]["/api/v1/organizations/{organization_id}/super-admins/first"]
    assert "get" in openapi["paths"]["/api/v1/organizations/{organization_id}/super-admins/invitations"]
    assert "post" in openapi["paths"]["/api/v1/organizations/{organization_id}/super-admins/invitations"]
    assert "get" in openapi["paths"]["/api/v1/organizations/{organization_id}/members"]
    assert "get" in openapi["paths"]["/api/v1/organizations/{organization_id}/members/{membership_id}"]
    assert "post" in openapi["paths"]["/api/v1/organizations/{organization_id}/members/invitations"]
    assert "get" in openapi["paths"]["/api/v1/organizations/{organization_id}/permissions"]
    assert "post" in openapi["paths"]["/api/v1/organizations/{organization_id}/roles"]
    assert "patch" in openapi["paths"]["/api/v1/organizations/{organization_id}/roles/{role_id}"]
    assert "post" in openapi["paths"]["/api/v1/organizations/{organization_id}/role-assignments"]
    assert "get" in openapi["paths"]["/api/v1/auth/login"]
    assert "get" in openapi["paths"]["/api/v1/auth/login/csrf"]
    assert "post" in openapi["paths"]["/api/v1/auth/login/username"]
    assert "post" in openapi["paths"]["/api/v1/auth/login/email/otp"]
    assert "post" in openapi["paths"]["/api/v1/auth/login/email/verify"]
    assert "post" in openapi["paths"]["/api/v1/auth/login/mobile/otp"]
    assert "post" in openapi["paths"]["/api/v1/auth/login/mobile/verify"]
    assert "post" in openapi["paths"]["/api/v1/auth/callback"]
    assert "get" in openapi["paths"]["/api/v1/auth/session"]
    assert "get" in openapi["paths"]["/api/v1/auth/csrf"]
    assert "get" in openapi["paths"]["/api/v1/auth/me"]
    assert "post" in openapi["paths"]["/api/v1/auth/logout"]
    assert "post" in openapi["paths"]["/api/v1/auth/username-availability"]
    assert "post" in openapi["paths"]["/api/v1/auth/register/username"]
    assert "post" in openapi["paths"]["/api/v1/auth/register/email"]
    assert "post" in openapi["paths"]["/api/v1/auth/register/email/otp"]
    assert "post" in openapi["paths"]["/api/v1/auth/register/email/verify"]
    assert "post" in openapi["paths"]["/api/v1/auth/register/mobile"]
    assert "post" in openapi["paths"]["/api/v1/auth/register/mobile/otp"]
    assert "post" in openapi["paths"]["/api/v1/auth/register/mobile/verify"]
    assert "post" in openapi["paths"]["/api/v1/auth/password/forgot"]
    assert "post" in openapi["paths"]["/api/v1/auth/password/reset"]
    assert "get" in openapi["paths"]["/api/v1/auth/contacts"]
    assert "post" in openapi["paths"]["/api/v1/auth/contacts/email/link"]
    assert "post" in openapi["paths"]["/api/v1/auth/contacts/email/verify"]
    assert "post" in openapi["paths"]["/api/v1/auth/contacts/mobile/link"]
    assert "post" in openapi["paths"]["/api/v1/auth/contacts/mobile/verify"]
    assert "post" in openapi["paths"]["/api/v1/invitations/check"]
    assert "post" in openapi["paths"]["/api/v1/invitations/accept"]


def test_organizations_endpoints_fail_closed_without_session() -> None:
    client = TestClient(create_app())
    r1 = client.get("/api/v1/organizations")
    assert r1.status_code == 401
    assert r1.json()["code"] == "UNAUTHENTICATED"

    r2 = client.get("/api/v1/organizations/1")
    assert r2.status_code == 401
    assert r2.json()["code"] == "UNAUTHENTICATED"

    r3 = client.post(
        "/api/v1/organizations",
        json={"legal_name": "Test", "display_name": "Test", "timezone": "Asia/Kolkata"},
    )
    assert r3.status_code == 401
    assert r3.json()["code"] == "UNAUTHENTICATED"

    r4 = client.patch(
        "/api/v1/organizations/1",
        json={"expected_row_version": 1, "display_name": "Nope"},
    )
    assert r4.status_code == 401
    assert r4.json()["code"] == "UNAUTHENTICATED"

    for action in ("deactivate", "activate"):
        r = client.post(
            f"/api/v1/organizations/1/{action}",
            json={"expected_row_version": 1, "reason": "Audit check"},
        )
        assert r.status_code == 401
        assert r.json()["code"] == "UNAUTHENTICATED"

    assert client.get("/api/v1/organizations/1/super-admins").status_code == 401
    assert (
        client.post(
            "/api/v1/organizations/1/super-admins/first",
            json={"login_email": "first@example.test"},
        ).status_code
        == 401
    )
    assert client.get("/api/v1/organizations/1/super-admins/invitations").status_code == 401
    assert (
        client.post(
            "/api/v1/organizations/1/super-admins/invitations",
            json={"invited_email": "next@example.test", "expires_at": "2030-01-01T00:00:00Z"},
        ).status_code
        == 401
    )
    assert client.post("/api/v1/organizations/1/super-admins/invitations/1/revoke").status_code == 401
    assert (
        client.post(
            "/api/v1/organizations/1/super-admins/1/revoke",
            json={"expected_row_version": 1},
        ).status_code
        == 401
    )

    assert client.get("/api/v1/organizations/1/members").status_code == 401
    assert client.get("/api/v1/organizations/1/members/1").status_code == 401
    assert client.get("/api/v1/organizations/1/members/invitations").status_code == 401
    assert (
        client.post(
            "/api/v1/organizations/1/members/invitations",
            json={
                "invited_email": "staff@example.test",
                "role_id": 1,
                "expires_at": "2030-01-01T00:00:00Z",
            },
        ).status_code
        == 401
    )
    assert client.post("/api/v1/organizations/1/members/invitations/1/revoke").status_code == 401
    assert (
        client.post(
            "/api/v1/organizations/1/members/1/revoke",
            json={"expected_row_version": 1},
        ).status_code
        == 401
    )

    assert client.get("/api/v1/organizations/1/permissions").status_code == 401
    assert client.get("/api/v1/organizations/1/roles").status_code == 401
    assert client.get("/api/v1/organizations/1/roles/1").status_code == 401
    assert (
        client.post(
            "/api/v1/organizations/1/roles",
            json={"role_code": "R1", "display_name": "Role 1", "permissions": ["role.view"]},
        ).status_code
        == 401
    )
    assert (
        client.patch(
            "/api/v1/organizations/1/roles/1",
            json={"expected_row_version": 1, "display_name": "Updated"},
        ).status_code
        == 401
    )
    assert client.get("/api/v1/organizations/1/role-assignments").status_code == 401
    assert (
        client.post(
            "/api/v1/organizations/1/role-assignments",
            json={"membership_id": 1, "role_id": 1, "scope_type": "TENANT"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/organizations/1/role-assignments/1/revoke",
            json={"expected_row_version": 1},
        ).status_code
        == 401
    )

    assert client.get("/api/v1/auth/login").status_code == 503
    assert client.get("/api/v1/auth/login?next=//evil.example").status_code == 422
    assert (
        client.post("/api/v1/auth/callback", json={"credential": "sub:test"}).status_code
        == 503
    )
    assert client.get("/api/v1/auth/session").status_code == 401
    assert client.get("/api/v1/auth/csrf").status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post("/api/v1/auth/logout").status_code == 401
    assert client.post("/api/v1/invitations/accept", json={"token": "abc"}).status_code == 401
    assert client.post("/api/v1/auth/username-availability", json={"username": ""}).status_code == 422
    assert (
        client.post(
            "/api/v1/auth/username-availability",
            json={"username": "a" * 65},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/auth/username-availability",
            json={"username": "valid.name", "extra": True},
        ).status_code
        == 422
    )


def test_csrf_token_binding_and_verification() -> None:
    token, _ = issue_csrf_token(42)
    assert verify_csrf_token(token, 42) is True
    assert verify_csrf_token(token, 99) is False
    assert verify_csrf_token(f"{token}tamper", 42) is False
    assert verify_csrf_token("", 42) is False


def test_username_normalization_and_validation() -> None:
    import pytest

    from app.authn.accounts import RESERVED_USERNAMES, normalize_username
    from app.errors import InvalidInput

    assert normalize_username("  Priya.Patel  ") == "priya.patel"
    assert normalize_username("a_b") == "a_b"
    assert normalize_username("u" * 32) == "u" * 32

    for bad in (
        "",
        "ab",
        "u" * 33,
        ".priya",
        "priya.",
        "_priya",
        "priya_",
        "priya..patel",
        "priya-patel",
        "priya patel",
        "priya@patel",
        123,
    ):
        with pytest.raises(InvalidInput):
            normalize_username(bad)

    for reserved in ("admin", "ADMIN", "Root", "System", "Support", "api", "auth"):
        assert reserved.lower() in RESERVED_USERNAMES
        with pytest.raises(InvalidInput):
            normalize_username(reserved)


def test_password_hashing_and_minimum_baseline_validation() -> None:
    import pytest

    from app.authn.passwords import hash_password, needs_rehash, validate_password, verify_password
    from app.errors import InvalidInput

    long_passphrase = "Correct Horse Battery Staple 2026 " + ("x" * 40)
    assert len(long_passphrase) > 64
    assert validate_password(long_passphrase, username="priya.patel", first_name="Priya", last_name="Patel") == long_passphrase

    pw_hash = hash_password(long_passphrase)
    assert pw_hash.startswith("$argon2id$")
    assert long_passphrase not in pw_hash
    assert verify_password(pw_hash, long_passphrase) is True
    assert verify_password(pw_hash, long_passphrase + "!") is False
    assert needs_rehash(pw_hash) is False

    for bad_pw in (
        "short1234",
        "               ",
        "aaaaaaaaaaaaaaaa",
        "password1234567",
        "my_priya.patel_passphrase",
        "PriyaSecretPassphrase1",
        "SecretPatelPassphrase1",
    ):
        with pytest.raises(InvalidInput):
            validate_password(bad_pw, username="priya.patel", first_name="Priya", last_name="Patel")

    client = TestClient(create_app(), base_url="https://testserver")
    register_payload = {
        "first_name": "Priya",
        "last_name": "Patel",
        "username": "priya.patel",
        "password": "Strong Passphrase Over 15",
        "password_confirmation": "Different Passphrase 15",
    }
    # AUTH-SEC-002: public registration is a mutation and needs the pre-auth CSRF pair.
    assert client.post("/api/v1/auth/register/username", json=register_payload).status_code == 403
    csrf_token = client.get("/api/v1/auth/login/csrf").json()["csrf_token"]
    assert (
        client.post(
            "/api/v1/auth/register/username",
            json=register_payload,
            headers={"X-CSRF-Token": csrf_token},
        ).status_code
        == 422
    )


def test_username_availability_opens_no_session_until_input_is_accepted(monkeypatch) -> None:
    """Rejected requests (422, 429) must not touch the database; accepted ones must."""
    from unittest.mock import MagicMock

    from app.audit.denials import RateLimiter
    from app.authn import accounts as authn_accounts
    from app.db.session import get_session

    opened: list[object] = []

    def counting_session():
        session = MagicMock(name="session")
        opened.append(session)
        yield session

    monkeypatch.setattr(
        authn_accounts,
        "check_username_availability",
        lambda session, username: {"username": username, "available": True},
    )
    app = create_app()
    app.dependency_overrides[get_session] = counting_session
    app.state.username_availability_limiter = RateLimiter(
        window=60, per_key=3, per_actor=3, total=50
    )
    client = TestClient(app, base_url="https://testserver")

    for bad in ("", "admin", "bad..name"):
        assert client.post("/api/v1/auth/username-availability", json={"username": bad}).status_code == 422
    assert client.post("/api/v1/auth/username-availability", json={}).status_code == 422
    assert opened == []

    app.state.username_availability_limiter = RateLimiter(
        window=60, per_key=1, per_actor=1, total=50
    )
    ok = client.post("/api/v1/auth/username-availability", json={"username": "arjun.k"})
    assert ok.status_code == 200
    assert ok.headers["Cache-Control"] == "no-store"
    assert len(opened) == 1

    limited = client.post("/api/v1/auth/username-availability", json={"username": "arjun.k"})
    assert limited.status_code == 429
    assert len(opened) == 1
