"""SEC-BOT-001 provider integration: the real Cloudflare Siteverify endpoint.

Opt-in only (``SCHOOL_ERP_TURNSTILE_PROVIDER_TEST=1``) because it needs outbound HTTPS.
It sends nothing but Cloudflare's *published test secrets* and their dummy token; no
repository data, account data or real credential leaves the machine. Every other
Turnstile test uses a controlled test double.
"""

from __future__ import annotations

import os

import pytest

from app.authn.turnstile import (
    OFFICIAL_VERIFY_URL,
    TurnstileAction,
    TurnstileConfig,
    TurnstileVerifier,
    urllib_transport,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("SCHOOL_ERP_TURNSTILE_PROVIDER_TEST") != "1",
    reason="real Cloudflare provider check is opt-in (SCHOOL_ERP_TURNSTILE_PROVIDER_TEST=1)",
)

DUMMY_TOKEN = "XXXX.DUMMY.TOKEN.XXXX"


def _verifier(secret: str) -> TurnstileVerifier:
    config = TurnstileConfig(enabled=True, secret_key=secret, timeout_seconds=10.0, test_secret=True,
                             verify_url=OFFICIAL_VERIFY_URL)
    return TurnstileVerifier(config, transport=urllib_transport, replay_guard=None)


def test_always_pass_test_secret_verifies_dummy_token():
    result = _verifier("1x0000000000000000000000000000000AA").verify(
        DUMMY_TOKEN, action=TurnstileAction.LOGIN, remote_ip=None
    )
    assert result.ok, result


def test_always_fail_test_secret_is_refused():
    result = _verifier("2x0000000000000000000000000000000AA").verify(
        DUMMY_TOKEN, action=TurnstileAction.LOGIN, remote_ip=None
    )
    assert not result.ok and result.reason == "TOKEN_INVALID"


def test_spent_token_test_secret_reports_duplicate():
    result = _verifier("3x0000000000000000000000000000000AA").verify(
        DUMMY_TOKEN, action=TurnstileAction.LOGIN, remote_ip=None
    )
    assert not result.ok and result.reason == "TOKEN_EXPIRED_OR_DUPLICATE"
