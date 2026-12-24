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
from tests.approved_permissions import APPROVED_PERMISSIONS


# The SCHOOL_PRINCIPAL composition approved with migration 0044.
APPROVED_PRINCIPAL_0044 = frozenset(
    {
        "academic_calendar.manage",
        "academic_capacity.approve",
        "academic_progression.manage",
        "academic.manage",
        "academic.view",
        "audit.view",
        "branding.manage",
        "branding.view",
        "campus_assignment.manage",
        "campus.manage",
        "campus.view",
        "committee.manage",
        "committee.view",
        "document_requirement.manage",
        "document.download",
        "document.manage",
        "document.verify",
        "document.view",
        "membership.invite_school",
        "membership.remove_school",
        "membership.view",
        "numbering.manage",
        "numbering.view",
        "organization.view",
        "policy.manage",
        "policy.view",
        "role.assign",
        "role.manage",
        "role.view",
        "school_regulatory.manage",
        "school_regulatory.verify",
        "school_regulatory.view",
        "school.administer",
        "school.manage",
        "school.view",
        "student_academic.search",
        "student_capacity.view",
        "student_certificate.configure",
        "student_certificate.correct",
        "student_certificate.issue",
        "student_certificate.view",
        "student_consent.record",
        "student_consent.view",
        "student_document.download",
        "student_document.manage",
        "student_document.verify",
        "student_document.view",
        "student_duplicate.review",
        "student_eligibility.evaluate",
        "student_eligibility.exception",
        "student_eligibility.manage",
        "student_enrollment.history",
        "student_enrollment.manage",
        "student_enrollment.view",
        "student_government_id.manage",
        "student_government_id.view",
        "student_history.view",
        "student_identifier.allocate",
        "student_identifier.correct",
        "student_identifier.view",
        "student_identity.correct",
        "student_import.execute",
        "student_import.upload",
        "student_import.view",
        "student_lifecycle.view",
        "student_match.review",
        "student_match.search",
        "student_placement.manage",
        "student_privacy.review",
        "student_privacy.submit",
        "student_privacy.view",
        "student_promotion.execute",
        "student_promotion.preview",
        "student_promotion.review",
        "student_readmission.manage",
        "student_register.decide",
        "student_register.manage",
        "student_regulatory.manage",
        "student_relationship.contact_view",
        "student_relationship.manage",
        "student_relationship.verify",
        "student_relationship.view",
        "student_report.export",
        "student_report.view",
        "student_retention.manage",
        "student_retention.view",
        "student_roster.view",
        "student_sensitive.view",
        "student_subject.manage",
        "student_subject.view",
        "student_transfer.complete",
        "student_transfer.decide",
        "student_transfer.request",
        "student_transfer.view",
        "student_withdrawal.manage",
        "student.manage",
        "student.view",
    }
)

EXCLUDED_FROM_PRINCIPAL = frozenset(
    {
        "membership.manage",
        "school_lifecycle.manage",
        "student_consent.configure",
        "student_exchange.use",
        "student_government_id.reveal",
        "student_privacy.approve",
        "student_retention.approve",
        "student_sensitive.manage",
    }
)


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
    assert set(CATALOGUE) == APPROVED_PERMISSIONS
    assert expected_new.issubset(CATALOGUE.keys())

    # Migration 0044 (RBAC-IMPL-001-R2) approved a 97-permission Principal template that
    # includes these. That supersedes this milestone's earlier "not in the Principal set".
    assert expected_new <= DEFAULT_PRINCIPAL_PERMISSIONS
    # Exact composition, not a count: any addition or removal needs an approved decision.
    # 0051 (SCH-014, Product Owner): the Principal also administers the School's approval rules.
    assert DEFAULT_PRINCIPAL_PERMISSIONS == APPROVED_PRINCIPAL_0044 | {"approval_policy.manage"}
    assert DEFAULT_PRINCIPAL_PERMISSIONS.isdisjoint(EXCLUDED_FROM_PRINCIPAL)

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
