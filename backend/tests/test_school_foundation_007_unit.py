"""Unit and structural tests for SCHOOL-FOUNDATION-007 (documents, branding, numbering)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.audit.events import TENANT_SUBJECTS
from app.authz.permissions import (
    CATALOGUE,
    DEFAULT_PRINCIPAL_PERMISSIONS,
    SUPPORT_GRANTABLE,
)
from app.documents.service import compute_renewal_state
from app.documents.storage import (
    DEFAULT_MAX_UPLOAD_BYTES,
    LocalTempStorageBackend,
    UnscannedStubScanner,
    configure_storage_backend,
    generate_opaque_storage_key,
    get_storage_backend,
    validate_upload_content,
)
from app.errors import InvalidInput
from app.numbering.service import validate_format_pattern


def test_permission_catalogue_and_principal_defaults_unchanged() -> None:
    expected_new = {
        "document.view",
        "document.manage",
        "document.download",
        "document.verify",
        "branding.view",
        "branding.manage",
        "numbering.view",
        "numbering.manage",
    }
    assert len(CATALOGUE) == 111  # +39 student (incl. 2 approval, 7 reporting/regulatory), +14 student lifecycle permissions
    assert expected_new.issubset(CATALOGUE.keys())

    # New permissions must NOT be added to DEFAULT_PRINCIPAL_PERMISSIONS.
    assert expected_new.isdisjoint(DEFAULT_PRINCIPAL_PERMISSIONS)

    # Support-grantable permissions must never allow reading document bytes or mutating records.
    assert "branding.view" in SUPPORT_GRANTABLE
    assert "numbering.view" in SUPPORT_GRANTABLE
    for forbidden in ("document.download", "document.manage", "document.verify", "document.view"):
        assert forbidden not in SUPPORT_GRANTABLE


def test_tenant_audit_subjects_registered() -> None:
    for subject in (
        "institutional_document",
        "institutional_document_version",
        "institutional_document_link",
        "institutional_branding_profile",
        "numbering_scheme",
        "numbering_allocation",
    ):
        assert subject in TENANT_SUBJECTS


def test_storage_backend_rejects_traversal_and_symlinks(tmp_path: Path) -> None:
    backend = LocalTempStorageBackend(tmp_path)
    key = generate_opaque_storage_key(42)
    assert backend.put_object(key, b"%PDF-1.4 test") == 13
    assert backend.exists(key)
    assert backend.get_object(key) == b"%PDF-1.4 test"

    for bad_key in (
        "../etc/passwd",
        "42/../../secret",
        "/abs/path",
        "42\\abc",
        "42/not-opaque",
        "42/abc\x00def",
    ):
        with pytest.raises(InvalidInput):
            backend.put_object(bad_key, b"data")
        with pytest.raises(InvalidInput):
            backend.get_object(bad_key)

    backend.delete_object(key)
    assert not backend.exists(key)


def test_storage_backend_fails_closed_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_storage_backend(None)
    monkeypatch.setenv("SCHOOL_ERP_ENV", "production")
    try:
        with pytest.raises(RuntimeError, match="fail-closed"):
            get_storage_backend()
    finally:
        configure_storage_backend(None)


def test_validate_upload_content_enforces_magic_bytes_size_and_markup() -> None:
    safe_name, media, digest = validate_upload_content(
        "../../fire_noc.pdf", "application/pdf", b"%PDF-1.7\nbody"
    )
    assert safe_name == "fire_noc.pdf"
    assert media == "application/pdf"
    assert len(digest) == 64

    # PNG magic signature
    _, png_media, _ = validate_upload_content(
        "logo.png", "image/png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    )
    assert png_media == "image/png"

    # Mismatched magic signature
    with pytest.raises(InvalidInput):
        validate_upload_content("fake.pdf", "application/pdf", b"\x89PNG\r\n\x1a\n")

    # SVG/HTML active markup rejected even as text/plain
    for payload in (b"<svg onload=alert(1)>", b"<html><body>x</body></html>", b"<script>1</script>"):
        with pytest.raises(InvalidInput):
            validate_upload_content("evil.txt", "text/plain", payload)

    # Unsupported media type (e.g., image/svg+xml)
    with pytest.raises(InvalidInput):
        validate_upload_content("logo.svg", "image/svg+xml", b"<svg/>")

    # Oversize upload rejected
    with pytest.raises(InvalidInput):
        validate_upload_content(
            "big.pdf",
            "application/pdf",
            b"%PDF-" + b"a" * DEFAULT_MAX_UPLOAD_BYTES,
        )

    assert UnscannedStubScanner().scan(b"abc", "text/plain") == "UNSCANNED"


def test_validate_format_pattern_strict_allowlist() -> None:
    assert (
        validate_format_pattern("{PREFIX}-{SCHOOL_CODE}-{AY}-{SEQ}{SUFFIX}")
        == "{PREFIX}-{SCHOOL_CODE}-{AY}-{SEQ}{SUFFIX}"
    )

    for bad_pattern in (
        "",
        "{PREFIX}-{YYYY}",  # missing {SEQ}
        "{SEQ}-{SEQ}",  # duplicate {SEQ}
        "{UNKNOWN}-{SEQ}",  # unknown token
        "{PREFIX}-{SEQ",  # malformed brace
        "{PREFIX} {SEQ}",  # whitespace not in safe pattern
        "{PREFIX};DROP-{SEQ}",  # unsafe punctuation
    ):
        with pytest.raises(InvalidInput):
            validate_format_pattern(bad_pattern)


def test_compute_renewal_state_transitions() -> None:
    today = date(2026, 6, 15)
    assert (
        compute_renewal_state(
            SimpleNamespace(status="ARCHIVED", expiry_date=None, renewal_due_on=None, renewal_reminder_days=None),
            today,
        )
        == "ARCHIVED"
    )
    assert (
        compute_renewal_state(
            SimpleNamespace(status="ACTIVE", expiry_date=None, renewal_due_on=None, renewal_reminder_days=None),
            today,
        )
        == "NO_EXPIRY"
    )
    assert (
        compute_renewal_state(
            SimpleNamespace(status="ACTIVE", expiry_date=date(2026, 6, 14), renewal_due_on=None, renewal_reminder_days=None),
            today,
        )
        == "EXPIRED"
    )
    assert (
        compute_renewal_state(
            SimpleNamespace(status="ACTIVE", expiry_date=date(2026, 7, 15), renewal_due_on=date(2026, 6, 15), renewal_reminder_days=30),
            today,
        )
        == "RENEWAL_DUE"
    )
    assert (
        compute_renewal_state(
            SimpleNamespace(status="ACTIVE", expiry_date=date(2026, 6, 30), renewal_due_on=None, renewal_reminder_days=30),
            today,
        )
        == "UPCOMING_RENEWAL"
    )
    assert (
        compute_renewal_state(
            SimpleNamespace(status="ACTIVE", expiry_date=date(2026, 12, 31), renewal_due_on=None, renewal_reminder_days=30),
            today,
        )
        == "VALID"
    )
