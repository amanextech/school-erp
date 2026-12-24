"""PRIVACY-LEGAL-001-BE integration tests (MariaDB, disposable database only).

LEGAL-001    versioned legal documents: roles, drafts, publication, immutability, public reads
PRIVACY-001  registration acknowledgement (optional and enforced), existing accounts,
             consent, data-rights and grievance requests, isolation
§15          role-assignment refusals no longer reveal the protected role before the
             permission check

All people, organizations and document texts are synthetic.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.authn import accounts as acct_service
from app.legal import consent as consent_service
from app.main import create_app
from app.platform import admin as platform_admin
from app.platform.models import LEGAL_EDITOR, LEGAL_PUBLISHER, PRIVACY
from tests import org_support as sup
from tests.authn_support import FakeEmailDeliveryAdapter
from tests.org_support import Sessions
from tests.test_security_foundation_001 import _client_as, _overrides, _public

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("clean_organizations")]

PASSWORD = "Synthetic Legal Passphrase 2026"
REQUIRED = ("DATA_COLLECTION_NOTICE", "PRIVACY_POLICY", "TERMS_OF_SERVICE")


# --------------------------------------------------------------------------- helpers


def _operator(sessions: Sessions, *roles: str) -> int:
    operator = sup.run(
        sessions.kw["info"]["migrator"],
        platform_admin.add_operator,
        login_email=f"legal-{uuid4().hex[:8]}@platform.test",
        role_code=roles[0],
    )
    for role in roles[1:]:
        sup.run(
            sessions.kw["info"]["migrator"],
            platform_admin.grant_operator_role,
            user_id=operator.user_id,
            role_code=role,
        )
    sup.verify_operator_email(sessions, operator.user_id)
    return operator.user_id


@pytest.fixture
def legal(sessions: Sessions):
    """An editor and a publisher client (different people)."""
    editor = _client_as(sessions, _operator(sessions, LEGAL_EDITOR))
    publisher = _client_as(sessions, _operator(sessions, LEGAL_PUBLISHER))
    return editor, publisher


def _draft(editor: TestClient, code: str, label: str = "1.0", **extra):
    body = {
        "version_label": label,
        "language": "en",
        "title": f"Synthetic {code} {label}",
        "content": f"# Synthetic {code}\n\nDraft text {label} for development tests only.",
        **extra,
    }
    return editor.post(f"/api/v1/platform/legal/documents/{code}/versions", json=body)


def _publish_version(publisher: TestClient, version: dict, **extra):
    return publisher.post(
        f"/api/v1/platform/legal/versions/{version['id']}/publish",
        json={"expected_row_version": version["row_version"], **extra},
    )


def _published(legal_clients, code: str, label: str = "1.0", **extra) -> dict:
    editor, publisher = legal_clients
    draft = _draft(editor, code, label, **extra)
    assert draft.status_code == 201, draft.text
    published = _publish_version(publisher, draft.json())
    assert published.status_code == 200, published.text
    return published.json()


def _publish_required(legal_clients) -> dict[str, dict]:
    return {code: _published(legal_clients, code) for code in REQUIRED}


def _anonymous(sessions: Sessions) -> TestClient:
    app = create_app()
    _overrides(app, sessions)
    return TestClient(app, base_url="https://testserver")


def _acks(versions: dict[str, dict]) -> list[dict]:
    return [
        {
            "document_version_id": versions[code]["id"],
            "action": "ACCEPTED" if code == "TERMS_OF_SERVICE" else "ACKNOWLEDGED",
        }
        for code in REQUIRED
    ]


def _register(client: TestClient, acks: list[dict] | None):
    body = {
        "first_name": "Meera",
        "last_name": "Iyer",
        "username": f"legal{uuid4().hex[:8]}",
        "password": PASSWORD,
        "password_confirmation": PASSWORD,
    }
    if acks is not None:
        body["legal_acceptances"] = acks
    return _public(client, "/api/v1/auth/register/username", body), body["username"]


def _count(sessions: Sessions, statement: str, **values) -> int:
    return sup.sql(sessions, statement, **values)[0][0]


# --------------------------------------------------------------------------- LEGAL-001


def test_catalogue_is_public_but_nothing_is_published_by_migration(sessions: Sessions) -> None:
    client = _anonymous(sessions)
    listed = client.get("/api/v1/legal/documents")
    assert listed.status_code == 200
    assert listed.headers["cache-control"] == "no-store"
    items = listed.json()["items"]
    assert {i["document_code"] for i in items} == {
        "PRIVACY_POLICY", "TERMS_OF_SERVICE", "COOKIE_POLICY", "DATA_COLLECTION_NOTICE",
        "DATA_RIGHTS_GRIEVANCE_POLICY", "SECURITY_PRIVACY_STATEMENT", "ACCEPTABLE_USE_POLICY",
    }
    assert all(i["current_versions"] == [] for i in items)
    assert client.get("/api/v1/legal/documents/PRIVACY_POLICY").status_code == 404
    assert client.get("/api/v1/legal/documents/INSTITUTIONAL_DPA").status_code == 404
    requirements = client.get("/api/v1/legal/registration-requirements").json()
    assert requirements["publication_complete"] is False and requirements["enforced"] is False
    assert requirements["activation_state"] == "FRONTEND_INTEGRATION_PENDING"
    assert [r["version"] for r in requirements["requirements"]] == [None, None, None]
    purposes = client.get("/api/v1/legal/purposes").json()["items"]
    assert len(purposes) == 6
    assert {p["legal_basis"] for p in purposes} == {"REVIEW_REQUIRED"}
    bot = next(p for p in purposes if p["purpose_code"] == "BOT_PROTECTION")
    assert bot["processing_context"] == "EXTERNAL_PROVIDER"


def test_only_explicitly_assigned_operators_draft_and_publish(sessions: Sessions, legal) -> None:
    # GROUP-B-LEGAL-AND-UX-001: the Platform Owner is no longer an outsider here; see
    # test_active_platform_owner_drafts_and_publishes_without_delegated_roles.
    editor, publisher = legal
    privacy_operator = _client_as(sessions, _operator(sessions, PRIVACY))
    tenant = sup.make_tenant(sessions, "L")
    tenant_admin = _client_as(sessions, tenant.admin.user_id)
    for outsider in (privacy_operator, tenant_admin):
        assert outsider.get("/api/v1/platform/legal/documents").status_code == 403
        assert _draft(outsider, "PRIVACY_POLICY").status_code == 403
    assert _anonymous(sessions).get("/api/v1/platform/legal/documents").status_code == 401

    assert _draft(publisher, "PRIVACY_POLICY").status_code == 403  # publishing is not drafting
    draft = _draft(editor, "PRIVACY_POLICY")
    assert draft.status_code == 201, draft.text
    version = draft.json()
    assert version["status"] == "DRAFT"
    # Drafts are invisible publicly and to operators without a legal role.
    assert _anonymous(sessions).get(f"/api/v1/legal/versions/{version['id']}").status_code == 404
    assert privacy_operator.get(f"/api/v1/platform/legal/versions/{version['id']}").status_code == 403
    assert _publish_version(editor, version).status_code == 403  # drafting is not publishing
    assert _publish_version(privacy_operator, version).status_code == 403
    published = _publish_version(publisher, version)
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "PUBLISHED"
    with sessions() as s:
        actions = [
            r[0] for r in s.execute(text(
                "SELECT action_code FROM platform_audit_event"
                " WHERE subject_kind = 'legal_document_version' ORDER BY id"
            ))
        ]
    assert actions == ["legal_document_version.drafted", "legal_document_version.published"]


def test_active_platform_owner_drafts_and_publishes_without_delegated_roles(
    sessions: Sessions, legal
) -> None:
    """GROUP-B-LEGAL-AND-UX-001: an ACTIVE PLATFORM_OWNER holds legal authority itself."""
    editor, publisher = legal
    owner_id = sessions.kw["info"]["platform_owner"]
    owner = _client_as(sessions, owner_id)
    # The owner holds no delegated legal role: the authority comes from PLATFORM_OWNER.
    roles = {
        r[0] for r in sup.sql(
            sessions,
            "SELECT a.role_code FROM platform_role_assignment a"
            " JOIN platform_operator o ON o.id = a.operator_id"
            " WHERE o.user_id = :u AND a.status = 'ACTIVE'",
            u=owner_id,
        )
    }
    assert roles == {"PLATFORM_OWNER"}

    # A version published by the delegated roles stays exactly as it was.
    first = _published(legal, "COOKIE_POLICY")
    assert owner.get("/api/v1/platform/legal/documents").status_code == 200

    # Draft, read, discard and publish as the owner.
    scrap = _draft(owner, "COOKIE_POLICY", "1.1")
    assert scrap.status_code == 201, scrap.text
    scrap = scrap.json()
    assert scrap["status"] == "DRAFT" and scrap["created_by_user_id"] == owner_id
    discarded = owner.post(
        f"/api/v1/platform/legal/versions/{scrap['id']}/discard",
        json={"expected_row_version": scrap["row_version"]},
    )
    assert discarded.status_code == 200 and discarded.json()["status"] == "DISCARDED"

    draft = _draft(owner, "COOKIE_POLICY", "2.0")
    assert draft.status_code == 201, draft.text
    draft = draft.json()
    assert owner.get(f"/api/v1/platform/legal/versions/{draft['id']}").status_code == 200
    # A stale row version is refused and changes nothing.
    stale = _publish_version(owner, {**draft, "row_version": draft["row_version"] + 1})
    assert stale.status_code == 409
    assert owner.get(f"/api/v1/platform/legal/versions/{draft['id']}").json()["status"] == "DRAFT"
    published = _publish_version(owner, draft)
    assert published.status_code == 200, published.text
    body = published.json()
    assert body["status"] == "PUBLISHED" and body["published_by_user_id"] == owner_id
    assert body["supersedes_version_id"] == first["id"]
    # Publication is final, for the owner too.
    assert _publish_version(owner, body).status_code == 409

    # The earlier publication is untouched and still public by id.
    before = _anonymous(sessions).get(f"/api/v1/legal/versions/{first['id']}")
    assert before.status_code == 200
    assert before.json()["content_sha256"] == first["content_sha256"]
    earlier = owner.get(f"/api/v1/platform/legal/versions/{first['id']}").json()
    assert earlier["status"] == "PUBLISHED"
    assert earlier["content_sha256"] == first["content_sha256"]

    # The delegated roles keep their own, separated, operations.
    assert _draft(editor, "COOKIE_POLICY", "3.0").status_code == 201
    assert _draft(publisher, "COOKIE_POLICY", "3.1").status_code == 403

    # Every owner action is audited with the owner as actor.
    events = sup.sql(
        sessions,
        "SELECT action_code, actor_id FROM platform_audit_event"
        " WHERE subject_kind = 'legal_document_version' AND subject_id IN (:a, :b)"
        " ORDER BY id",
        a=scrap["id"],
        b=draft["id"],
    )
    assert [tuple(e) for e in events] == [
        ("legal_document_version.drafted", owner_id),
        ("legal_document_version.discarded", owner_id),
        ("legal_document_version.drafted", owner_id),
        ("legal_document_version.published", owner_id),
    ]


def test_published_versions_are_immutable_hashed_and_superseded(sessions: Sessions, legal) -> None:
    editor, publisher = legal
    first = _published(legal, "PRIVACY_POLICY", "1.0")
    assert _publish_version(publisher, first).status_code == 409
    discard = editor.post(
        f"/api/v1/platform/legal/versions/{first['id']}/discard",
        json={"expected_row_version": first["row_version"]},
    )
    assert discard.status_code == 409
    assert _draft(editor, "PRIVACY_POLICY", "1.0").status_code == 409  # label in use

    public = _anonymous(sessions)
    body = public.get("/api/v1/legal/documents/PRIVACY_POLICY").json()
    assert body["id"] == first["id"] and body["content_format"] == "text/markdown"
    assert body["content_sha256"] == hashlib.sha256(body["content"].encode()).hexdigest()

    second = _published(legal, "PRIVACY_POLICY", "1.1")
    assert second["supersedes_version_id"] == first["id"]
    assert public.get("/api/v1/legal/documents/PRIVACY_POLICY").json()["id"] == second["id"]
    history = public.get("/api/v1/legal/documents/PRIVACY_POLICY/versions").json()["items"]
    assert [v["id"] for v in history] == [second["id"], first["id"]]
    old = public.get(f"/api/v1/legal/versions/{first['id']}")
    assert old.status_code == 200 and old.json()["content"] == body["content"]

    # A discarded draft frees nothing published and is never public.
    draft = _draft(editor, "PRIVACY_POLICY", "1.2").json()
    gone = editor.post(
        f"/api/v1/platform/legal/versions/{draft['id']}/discard",
        json={"expected_row_version": draft["row_version"]},
    )
    assert gone.status_code == 200 and gone.json()["status"] == "DISCARDED"
    assert public.get(f"/api/v1/legal/versions/{draft['id']}").status_code == 404


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("content", "Hello <script>alert(1)</script>"),
        ("content", "Read [this](javascript:alert(1))"),
        ("content", "<!-- hidden -->"),
        ("content", "<img src=x onerror=alert(1)>"),
        ("content", "[x](data:text/html;base64,PHNjcmlwdD4=)"),
        ("title", "Policy <b>bold</b>"),
        ("language", "EN"),
        ("version_label", "1.0 final"),
    ],
)
def test_unsafe_or_malformed_content_is_refused(legal, field: str, value: str) -> None:
    editor, _ = legal
    response = _draft(editor, "TERMS_OF_SERVICE", **{field: value})
    assert response.status_code == 422, response.text


def test_internal_documents_are_never_served_publicly(sessions: Sessions, legal) -> None:
    dpa = _published(legal, "INSTITUTIONAL_DPA")
    public = _anonymous(sessions)
    assert public.get("/api/v1/legal/documents/INSTITUTIONAL_DPA").status_code == 404
    assert public.get(f"/api/v1/legal/versions/{dpa['id']}").status_code == 404
    assert public.get("/api/v1/legal/documents/INSTITUTIONAL_DPA/versions").status_code == 404
    codes = {i["document_code"] for i in public.get("/api/v1/legal/documents").json()["items"]}
    assert "INSTITUTIONAL_DPA" not in codes


def test_effective_dates_cannot_be_backdated_and_future_versions_wait(
    sessions: Sessions, legal
) -> None:
    editor, publisher = legal
    current = _published(legal, "COOKIE_POLICY", "1.0")
    draft = _draft(editor, "COOKIE_POLICY", "2.0").json()
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    assert _publish_version(publisher, draft, effective_from=past).status_code == 422
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    scheduled = _publish_version(publisher, draft, effective_from=future)
    assert scheduled.status_code == 200, scheduled.text
    public = _anonymous(sessions)
    assert public.get("/api/v1/legal/documents/COOKIE_POLICY").json()["id"] == current["id"]
    history = public.get("/api/v1/legal/documents/COOKIE_POLICY/versions").json()["items"]
    assert [v["id"] for v in history] == [current["id"]]


# --------------------------------------------------------------------------- registration


def test_optional_mode_records_supplied_acknowledgements_with_the_account(
    sessions: Sessions, legal
) -> None:
    versions = _publish_required(legal)
    client = _anonymous(sessions)
    created, _ = _register(client, _acks(versions))
    assert created.status_code == 201, created.text
    user_id = created.json()["user_id"]
    rows = sup.sql(
        sessions,
        "SELECT document_version_id, action, context FROM policy_acceptance"
        " WHERE user_id = :u ORDER BY document_version_id",
        u=user_id,
    )
    assert sorted(rows) == sorted(
        (a["document_version_id"], a["action"], "REGISTRATION") for a in _acks(versions)
    )
    # Acknowledging notices is not consent to anything.
    assert _count(sessions, "SELECT COUNT(*) FROM consent_record WHERE user_id = :u", u=user_id) == 0
    # Without enforcement, the current journey still works unchanged.
    plain, _ = _register(client, None)
    assert plain.status_code == 201
    assert _count(
        sessions, "SELECT COUNT(*) FROM policy_acceptance WHERE user_id = :u",
        u=plain.json()["user_id"],
    ) == 0


def test_enforced_registration_fails_closed_and_requires_current_versions(
    sessions: Sessions, legal, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCHOOL_ERP_LEGAL_ACCEPTANCE", "enforce")
    client = _anonymous(sessions)
    pending, username = _register(client, [])
    assert pending.status_code == 503 and pending.json()["code"] == "LEGAL_PUBLICATION_PENDING"
    assert _count(sessions, "SELECT COUNT(*) FROM user_account WHERE username = :n", n=username) == 0

    versions = _publish_required(legal)
    state = client.get("/api/v1/legal/registration-requirements").json()
    assert state["activation_state"] == "ENFORCEMENT_ENABLED" and state["publication_complete"]

    missing, username = _register(client, _acks(versions)[:2])
    assert missing.status_code == 422 and missing.json()["code"] == "LEGAL_ACCEPTANCE_REQUIRED"
    assert _count(sessions, "SELECT COUNT(*) FROM user_account WHERE username = :n", n=username) == 0

    wrong = _acks(versions)
    wrong[1] = {**wrong[1], "action": "ACCEPTED"}  # the Privacy Policy is acknowledged
    bad, _ = _register(client, wrong)
    assert bad.status_code == 422 and bad.json()["code"] == "LEGAL_VERSION_INVALID"

    unknown = _acks(versions)
    unknown[0] = {**unknown[0], "document_version_id": 999_999_999}
    assert _register(client, unknown)[0].json()["code"] == "LEGAL_VERSION_INVALID"

    stale = _acks(versions)
    _published(legal, "TERMS_OF_SERVICE", "1.1")
    outdated, _ = _register(client, stale)
    assert outdated.status_code == 409 and outdated.json()["code"] == "LEGAL_VERSION_OUTDATED"

    versions["TERMS_OF_SERVICE"] = client.get(
        "/api/v1/legal/documents/TERMS_OF_SERVICE"
    ).json()
    # A fresh client: the registration rate limit (5 per window) is not under test here.
    ok, _ = _register(_anonymous(sessions), _acks(versions))
    assert ok.status_code == 201, ok.text
    assert _count(
        sessions, "SELECT COUNT(*) FROM policy_acceptance WHERE user_id = :u",
        u=ok.json()["user_id"],
    ) == 3


def test_email_registration_takes_the_notice_before_collecting_the_address(
    sessions: Sessions, legal, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCHOOL_ERP_LEGAL_ACCEPTANCE", "enforce")
    versions = _publish_required(legal)
    email = f"legal.{uuid4().hex[:8]}@synthetic.example"
    authority = sessions.kw["info"]["authority"]
    from app.errors import LegalRequirement

    with authority() as s, pytest.raises(LegalRequirement):
        acct_service.begin_email_registration(s, first_name="Ravi", last_name="Nair", email=email)
    assert _count(
        sessions, "SELECT COUNT(*) FROM email_registration_intent WHERE email = :e", e=email
    ) == 0  # nothing about the person was stored

    with authority() as s:
        begun = acct_service.begin_email_registration(
            s, first_name="Ravi", last_name="Nair", email=email, legal_acceptances=_acks(versions)
        )
    adapter = FakeEmailDeliveryAdapter()
    with authority() as s:
        _body, pending = acct_service.issue_email_registration_otp(
            s, intent_token=begun["intent_token"], email_adapter=adapter
        )
    with authority() as s:
        acct_service.dispatch_login_otp_delivery(s, pending=pending, email_adapter=adapter)
    with authority() as s:
        account = acct_service.complete_email_registration(
            s, intent_token=begun["intent_token"], otp_code=str(adapter.sent[-1]["otp_code"])
        )
    assert _count(
        sessions,
        "SELECT COUNT(*) FROM policy_acceptance WHERE user_id = :u AND context = 'REGISTRATION'",
        u=account.id,
    ) == 3


def test_existing_accounts_get_no_backdated_evidence_and_are_asked_to_act(
    sessions: Sessions, legal
) -> None:
    user_id = sup.verified_user(sessions, f"existing.{uuid4().hex[:6]}@synthetic.example")
    versions = _publish_required(legal)
    client = _client_as(sessions, user_id)
    status_ = client.get("/api/v1/account/legal-status").json()
    assert status_["action_required"] is True
    assert {d["reason"] for d in status_["documents"]} == {"NOT_YET_CONFIRMED"}
    assert _count(sessions, "SELECT COUNT(*) FROM policy_acceptance WHERE user_id = :u", u=user_id) == 0

    first = client.post("/api/v1/account/legal-acceptances", json={"acceptances": _acks(versions)})
    assert first.status_code == 200 and len(first.json()["recorded"]) == 3
    again = client.post("/api/v1/account/legal-acceptances", json={"acceptances": _acks(versions)})
    assert again.status_code == 200 and again.json()["recorded"] == []  # idempotent
    assert client.get("/api/v1/account/legal-status").json()["action_required"] is False

    _published(legal, "PRIVACY_POLICY", "1.1")  # editorial update
    after_minor = client.get("/api/v1/account/legal-status").json()
    assert after_minor["action_required"] is False
    _published(legal, "TERMS_OF_SERVICE", "2.0", material_change=True)
    after_major = client.get("/api/v1/account/legal-status").json()
    terms = next(d for d in after_major["documents"] if d["document_code"] == "TERMS_OF_SERVICE")
    assert after_major["action_required"] and terms["reason"] == "MATERIAL_CHANGE"
    # Earlier evidence is kept, never overwritten.
    assert _count(sessions, "SELECT COUNT(*) FROM policy_acceptance WHERE user_id = :u", u=user_id) == 3
    # Data-rights access never depends on confirming anything.
    assert client.get("/api/v1/account/privacy-requests").status_code == 200


# --------------------------------------------------------------------------- consent


@pytest.fixture
def consent_purpose(sessions: Sessions):
    """A synthetic optional, consent-based purpose (none exists in the product yet)."""
    code = "SYNTHETIC_UPDATES"
    sup.sql(
        sessions,
        "INSERT INTO processing_purpose (purpose_code, description, data_categories,"
        " processing_context, legal_basis, notice_document_id, consent_required, is_optional,"
        " status) SELECT :c, 'Synthetic optional updates (test only).', JSON_ARRAY('email'),"
        " 'PLATFORM_ACCOUNT', 'CONSENT', id, 1, 1, 'ACTIVE' FROM legal_document"
        " WHERE document_code = 'PRIVACY_POLICY'",
        c=code,
    )
    yield code
    sup.sql(
        sessions,
        "DELETE c FROM consent_record c JOIN processing_purpose p ON p.id = c.purpose_id"
        " WHERE p.purpose_code = :c",
        c=code,
    )
    sup.sql(sessions, "DELETE FROM processing_purpose WHERE purpose_code = :c", c=code)


def test_consent_is_explicit_append_only_withdrawable_and_regrantable(
    sessions: Sessions, legal, consent_purpose: str
) -> None:
    notice = _published(legal, "PRIVACY_POLICY")
    user_id = sup.verified_user(sessions, f"consent.{uuid4().hex[:6]}@synthetic.example")
    client = _client_as(sessions, user_id)
    items = client.get("/api/v1/account/consents").json()["items"]
    assert [(i["purpose_code"], i["status"]) for i in items] == [(consent_purpose, "NOT_GIVEN")]

    def grant(version_id: int):
        return client.post(
            "/api/v1/account/consents",
            json={"purpose_code": consent_purpose, "notice_version_id": version_id},
        )

    assert grant(999_999_999).json()["code"] == "LEGAL_VERSION_INVALID"
    assert grant(notice["id"]).json()["status"] == "GRANTED"
    assert grant(notice["id"]).status_code == 200  # idempotent
    records = "SELECT COUNT(*) FROM consent_record WHERE user_id = :u"
    assert _count(sessions, records, u=user_id) == 1
    withdraw = client.post(f"/api/v1/account/consents/{consent_purpose}/withdraw")
    assert withdraw.json()["status"] == "WITHDRAWN"
    client.post(f"/api/v1/account/consents/{consent_purpose}/withdraw")  # nothing to withdraw
    assert _count(sessions, records, u=user_id) == 2
    with sessions() as s:
        assert consent_service.consent_is_active(s, user_id, consent_purpose) is False
    _published(legal, "PRIVACY_POLICY", "1.1")
    assert grant(notice["id"]).json()["code"] == "LEGAL_VERSION_OUTDATED"
    current = client.get("/api/v1/legal/documents/PRIVACY_POLICY").json()["id"]
    assert grant(current).json()["status"] == "GRANTED"
    with sessions() as s:
        assert consent_service.consent_is_active(s, user_id, consent_purpose) is True
    history = client.get("/api/v1/account/consents/history").json()["items"]
    assert [h["event_type"] for h in history] == ["GRANTED", "WITHDRAWN", "GRANTED"]
    # Purposes not based on consent cannot be "consented" to.
    refused = client.post(
        "/api/v1/account/consents",
        json={"purpose_code": "ACCOUNT_REGISTRATION", "notice_version_id": current},
    )
    assert refused.status_code == 409


def test_consent_history_is_private_to_the_account(
    sessions: Sessions, legal, consent_purpose: str
) -> None:
    notice = _published(legal, "PRIVACY_POLICY")
    alice = _client_as(sessions, sup.verified_user(sessions, f"a.{uuid4().hex[:6]}@synthetic.example"))
    bob = _client_as(sessions, sup.verified_user(sessions, f"b.{uuid4().hex[:6]}@synthetic.example"))
    alice.post("/api/v1/account/consents",
               json={"purpose_code": consent_purpose, "notice_version_id": notice["id"]})
    assert bob.get("/api/v1/account/consents/history").json()["items"] == []
    assert bob.get("/api/v1/account/consents").json()["items"][0]["status"] == "NOT_GIVEN"


# --------------------------------------------------------------------------- requests


@pytest.fixture
def institutions(sessions: Sessions):
    a = sup.make_tenant(sessions, "PA")
    b = sup.make_tenant(sessions, "PB")
    member = sup.make_person(sessions, a, "requester")
    bystander = sup.make_person(sessions, a, "bystander")
    return a, b, member, bystander


def _submit(client: TestClient, **overrides):
    body = {
        "category": "CORRECTION",
        "processing_context": "INSTITUTIONAL",
        "details": "Please correct the spelling of my synthetic surname.",
        **overrides,
    }
    return client.post("/api/v1/account/privacy-requests", json=body)


def test_requests_are_scoped_to_the_requester_and_the_institution(
    sessions: Sessions, institutions
) -> None:
    a, b, member, bystander = institutions
    requester = _client_as(sessions, member.user_id)
    other = _client_as(sessions, bystander.user_id)

    created = _submit(requester, organization_id=a.organization.id)
    assert created.status_code == 201, created.text
    request = created.json()
    assert request["status"] == "SUBMITTED" and request["reference"].startswith("PR")
    # Not related to Trust B: it does not exist for this person.
    assert _submit(requester, organization_id=b.organization.id).status_code == 404
    assert _submit(requester, processing_context="PLATFORM_ACCOUNT",
                   organization_id=a.organization.id).status_code == 422
    key = str(uuid4())
    first = _submit(requester, organization_id=a.organization.id, request_key=key).json()
    assert _submit(requester, organization_id=a.organization.id, request_key=key).json()["id"] == first["id"]
    assert _submit(requester, organization_id=a.organization.id, request_key=key,
                   details="Different text.").status_code == 409

    assert other.get(f"/api/v1/account/privacy-requests/{request['id']}").status_code == 404
    assert other.get("/api/v1/account/privacy-requests").json()["items"] == []
    mine = requester.get("/api/v1/account/privacy-requests").json()["items"]
    assert {r["id"] for r in mine} == {request["id"], first["id"]}

    admin_a = _client_as(sessions, a.admin.user_id)
    admin_b = _client_as(sessions, b.admin.user_id)
    path_a = f"/api/v1/organizations/{a.organization.id}/privacy-requests"
    listed = admin_a.get(path_a)
    assert listed.status_code == 200 and listed.json()["total"] == 2
    detail = admin_a.get(f"{path_a}/{request['id']}").json()
    assert detail["requester"]["user_id"] == member.user_id
    # Another institution's administrator, and a member without the permission, are refused.
    assert admin_b.get(path_a).status_code == 403
    assert admin_b.get(
        f"/api/v1/organizations/{b.organization.id}/privacy-requests/{request['id']}"
    ).status_code == 404
    assert other.get(path_a).status_code == 403
    # Platform operators get no access to institutional requests.
    owner = _client_as(sessions, sessions.kw["info"]["platform_owner"])
    assert owner.get(path_a).status_code == 403
    privacy_operator = _client_as(sessions, _operator(sessions, PRIVACY))
    assert privacy_operator.get(f"/api/v1/platform/privacy-requests/{request['id']}").status_code == 404
    assert privacy_operator.get("/api/v1/platform/privacy-requests").json()["total"] == 0


def test_handling_follows_the_workflow_and_keeps_full_history(
    sessions: Sessions, institutions
) -> None:
    a, _, member, _ = institutions
    requester = _client_as(sessions, member.user_id)
    admin = _client_as(sessions, a.admin.user_id)
    request = _submit(requester, organization_id=a.organization.id, category="ERASURE").json()
    base = f"/api/v1/organizations/{a.organization.id}/privacy-requests/{request['id']}"

    def move(to_status: str, version: int, note: str | None = None):
        return admin.post(f"{base}/transition",
                          json={"to_status": to_status, "note": note, "expected_row_version": version})

    assert move("RESOLVED", request["row_version"]).status_code == 422  # a note is required
    step = move("IN_REVIEW", request["row_version"])
    assert step.status_code == 200
    assert move("IN_REVIEW", request["row_version"]).status_code == 409  # stale version
    step = move("AWAITING_REQUESTER", step.json()["row_version"], "Which record do you mean?")
    reply = requester.post(
        f"/api/v1/account/privacy-requests/{request['id']}/reply",
        json={"note": "The synthetic 2025 enquiry record.", "expected_row_version": step.json()["row_version"]},
    )
    assert reply.status_code == 200 and reply.json()["status"] == "IN_REVIEW"
    done = move("RESOLVED", reply.json()["row_version"], "Decision recorded; deletion is reviewed separately.")
    assert done.status_code == 200 and done.json()["closed_at"]
    withdraw = requester.post(f"/api/v1/account/privacy-requests/{request['id']}/withdraw",
                              json={"expected_row_version": done.json()["row_version"]})
    assert withdraw.status_code == 409
    history = requester.get(f"/api/v1/account/privacy-requests/{request['id']}").json()["history"]
    assert [h["to_status"] for h in history] == [
        "SUBMITTED", "IN_REVIEW", "AWAITING_REQUESTER", "IN_REVIEW", "RESOLVED"
    ]
    assert [h["actor_type"] for h in history] == [
        "REQUESTER", "TENANT_USER", "TENANT_USER", "REQUESTER", "TENANT_USER"
    ]
    # Nothing was deleted: the account still exists.
    assert _count(sessions, "SELECT COUNT(*) FROM user_account WHERE id = :u", u=member.user_id) == 1


def test_nobody_handles_their_own_request_and_platform_requests_stay_on_the_platform(
    sessions: Sessions, institutions
) -> None:
    a, _, _, _ = institutions
    admin = _client_as(sessions, a.admin.user_id)
    own = _submit(admin, organization_id=a.organization.id, category="ACCESS").json()
    refused = admin.post(
        f"/api/v1/organizations/{a.organization.id}/privacy-requests/{own['id']}/transition",
        json={"to_status": "IN_REVIEW", "expected_row_version": own["row_version"]},
    )
    assert refused.status_code == 403 and refused.json()["code"] == "SELF_HANDLING"

    platform_request = _submit(admin, processing_context="PLATFORM_ACCOUNT",
                               category="GRIEVANCE", organization_id=None).json()
    privacy_operator = _client_as(sessions, _operator(sessions, PRIVACY))
    listed = privacy_operator.get("/api/v1/platform/privacy-requests").json()
    assert [r["id"] for r in listed["items"]] == [platform_request["id"]]
    moved = privacy_operator.post(
        f"/api/v1/platform/privacy-requests/{platform_request['id']}/transition",
        json={"to_status": "IN_REVIEW", "expected_row_version": platform_request["row_version"]},
    )
    assert moved.status_code == 200
    # The institution never sees a platform-account request.
    assert admin.get(
        f"/api/v1/organizations/{a.organization.id}/privacy-requests/{platform_request['id']}"
    ).status_code == 404
    owner = _client_as(sessions, sessions.kw["info"]["platform_owner"])
    assert owner.get("/api/v1/platform/privacy-requests").status_code == 403


# --------------------------------------------------------------------------- §15


def test_role_assignment_refusals_do_not_reveal_the_protected_role(sessions: Sessions) -> None:
    a = sup.make_tenant(sessions, "R")
    member = sup.make_person(sessions, a, "plain")
    ordinary = sup.make_role(sessions, a, "ORDINARY_VIEWER", ("school.view",))
    protected = sup.administrator_role(sessions, a)
    client = _client_as(sessions, member.user_id)
    path = f"/api/v1/organizations/{a.organization.id}/role-assignments"

    def assign(role_id: int):
        return client.post(path, json={"membership_id": member.membership.id,
                                       "role_id": role_id, "scope_type": "TENANT"})

    answers = {assign(r).status_code for r in (protected.id, ordinary.id, 2_000_000_000)}
    assert answers == {403}  # the same answer whatever the role, protected or not

    admin_assignment = sup.sql(
        sessions,
        "SELECT id, row_version FROM role_assignment WHERE organization_id = :o AND role_id = :r",
        o=a.organization.id, r=protected.id,
    )[0]
    revokes = {
        client.post(f"{path}/{assignment_id}/revoke", json={"expected_row_version": 1}).status_code
        for assignment_id in (admin_assignment[0], 2_000_000_000)
    }
    assert revokes == {403}  # neither existence nor kind is disclosed

    # The authorized administrator is still told to use the super-admins workflow.
    admin = _client_as(sessions, a.admin.user_id)
    other = sup.make_person(sessions, a, "other")
    conflict = admin.post(path, json={"membership_id": other.membership.id,
                                      "role_id": protected.id, "scope_type": "TENANT"})
    assert conflict.status_code == 409
    revoke = admin.post(f"{path}/{admin_assignment[0]}/revoke",
                        json={"expected_row_version": admin_assignment[1]})
    assert revoke.status_code == 409
