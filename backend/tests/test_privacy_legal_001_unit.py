"""PRIVACY-LEGAL-001-BE unit tests (no database)."""

from __future__ import annotations

import hashlib

import pytest

from app.authn.config import SecurityConfigurationError
from app.authz.permissions import CATALOGUE, SCHOOL_APPLICABLE, SUPPORT_GRANTABLE
from app.errors import InvalidInput
from app.legal import activation
from app.legal.documents import content_hash, language_value, normalize_content
from app.legal.models import DOCUMENTS, INTERNAL, PUBLIC
from app.main import create_app
from app.platform.models import LEGAL_EDITOR, LEGAL_PUBLISHER, OWNER, PLATFORM_ROLES, PRIVACY
from tests.test_auth_sec_002_unit import _prod_env


@pytest.mark.parametrize(
    ("env", "state"),
    [
        ({}, activation.FRONTEND_PENDING),
        ({"SCHOOL_ERP_LEGAL_FRONTEND_INTEGRATED": "1"}, activation.PUBLICATION_PENDING),
        ({"SCHOOL_ERP_LEGAL_ACCEPTANCE": "enforce"}, activation.ENFORCEMENT_ENABLED),
    ],
)
def test_activation_states_before_publication(env: dict, state: str) -> None:
    assert activation.activation_state(published=False, env=env) == state


def test_ready_but_not_enforced_is_capability_available() -> None:
    env = {"SCHOOL_ERP_LEGAL_FRONTEND_INTEGRATED": "1"}
    assert activation.activation_state(published=True, env=env) == activation.CAPABILITY_AVAILABLE


def test_production_defaults_to_enforcement_and_refuses_optional() -> None:
    assert activation.acceptance_mode({"SCHOOL_ERP_ENV": "production"}) == "enforce"
    assert activation.acceptance_mode({"SCHOOL_ERP_ENV": "development"}) == "optional"
    assert activation.acceptance_mode({"SCHOOL_ERP_ENV": "staging"}) == "optional"
    with pytest.raises(SecurityConfigurationError):
        activation.validate_configuration(
            {"SCHOOL_ERP_ENV": "production", "SCHOOL_ERP_LEGAL_ACCEPTANCE": "optional"}
        )
    with pytest.raises(SecurityConfigurationError):
        activation.acceptance_mode({"SCHOOL_ERP_LEGAL_ACCEPTANCE": "bypass"})


def test_production_app_does_not_start_with_legal_notices_optional(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.authn.abuse import InMemorySharedRateLimiterBackend

    _prod_env(monkeypatch)
    monkeypatch.setenv("SCHOOL_ERP_LEGAL_ACCEPTANCE", "optional")
    with pytest.raises(SecurityConfigurationError, match="LEGAL_ACCEPTANCE"):
        create_app(rate_limiter_backend=InMemorySharedRateLimiterBackend())
    monkeypatch.delenv("SCHOOL_ERP_LEGAL_ACCEPTANCE")
    create_app(rate_limiter_backend=InMemorySharedRateLimiterBackend())  # enforce by default


@pytest.mark.parametrize(
    "content",
    [
        "<script>alert(1)</script>",
        "text < b>bold",
        "<!doctype html>",
        "[a](JavaScript:alert(1))",
        "[a](vbscript:msgbox)",
        "![x](data:image/svg+xml;base64,AAAA)",
        "bell\x07",
        "   ",
    ],
)
def test_executable_or_hidden_content_is_refused(content: str) -> None:
    with pytest.raises(InvalidInput):
        normalize_content(content)


def test_markdown_is_kept_and_hashed_after_line_ending_normalization() -> None:
    text = normalize_content("# Title\r\n\r\n* item with 5 < 6 maths\r\n[link](https://example.com)\r\n")
    assert text == "# Title\n\n* item with 5 < 6 maths\n[link](https://example.com)"
    assert content_hash(text) == hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.mark.parametrize("value", ["en", "hi", "en-IN", "kok"])
def test_language_tags(value: str) -> None:
    assert language_value(value) == value


@pytest.mark.parametrize("value", ["EN", "english", "en_in", "", "e"])
def test_bad_language_tags(value: str) -> None:
    with pytest.raises(InvalidInput):
        language_value(value)


def test_catalogue_keeps_future_documents_internal() -> None:
    assert sum(1 for a in DOCUMENTS.values() if a == PUBLIC) == 7
    assert {c for c, a in DOCUMENTS.items() if a == INTERNAL} == {
        "INSTITUTIONAL_DPA", "PARENTAL_CONSENT_NOTICE", "DATA_RETENTION_POLICY",
        "BREACH_RESPONSE_POLICY",
    }


def test_new_permissions_are_organization_wide_and_never_support_grantable() -> None:
    for code in ("privacy_request.view", "privacy_request.manage"):
        assert code in CATALOGUE
        assert code not in SCHOOL_APPLICABLE
        assert code not in SUPPORT_GRANTABLE


def test_legal_roles_are_separate_platform_roles() -> None:
    assert {LEGAL_EDITOR, LEGAL_PUBLISHER, PRIVACY} <= PLATFORM_ROLES
    assert len({OWNER, LEGAL_EDITOR, LEGAL_PUBLISHER, PRIVACY}) == 4


def test_registration_contract_carries_optional_legal_acceptances() -> None:
    schemas = create_app().openapi()["components"]["schemas"]
    for name in ("UsernameRegisterIn", "MobileRegisterIn", "EmailRegisterIn"):
        assert "legal_acceptances" in schemas[name]["properties"]
        assert "legal_acceptances" not in schemas[name].get("required", [])
    assert set(schemas["LegalAcceptanceIn"]["properties"]["action"]["enum"]) == {
        "ACKNOWLEDGED", "ACCEPTED",
    }
