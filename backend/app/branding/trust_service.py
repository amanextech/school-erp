"""TRUST-019 services: Trust branding and official institutional identity.

Reuses the SCH-030 ``institutional_branding_profile`` table (Trust = ``TENANT`` scope), its validators and its
draft / activate / replace / retire lifecycle (``activate_profile_in_scope`` and ``retire_profile_in_scope``),
and the TRUST-017 Trust document service and storage abstraction for the logo (a Trust document of category
``BRAND_LOGO``; versions are append-only, so a failed replacement never disturbs the previous logo).

Legal identity (registered name, address, contact) is read from the Trust legal profile or the Organization
record and is never stored or overridden here. School fallback covers presentation values only.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.branding import service as branding
from app.branding.models import InstitutionalBrandingProfile
from app.documents import trust_service as trust_docs
from app.documents.models import InstitutionalDocument, InstitutionalDocumentVersion
from app.documents.storage import get_storage_backend, require_consumable_version, validate_upload_content
from app.errors import AccessDenied, Conflict, InvalidInput, NotFound
from app.legal_entity.models import OrganizationLegalProfile
from app.organizations.models import Organization
from app.organizations.school_scope import enforce_school_context as _enforce_school_ctx, require_school as _require_school

LOGO_CATEGORY = "BRAND_LOGO"
LOGO_MEDIA_TYPES = frozenset({"image/png", "image/jpeg"})
# Presentation values a School may inherit from the Trust when it has not configured its own.
FALLBACK_FIELDS = ("logo", "primary_color_hex", "secondary_color_hex", "accent_color_hex", "tagline")
_URL = re.compile(r"^https?://[^\s/$.?#][^\s]{0,290}$", re.IGNORECASE)


def _authorize(session: Session, ctx: AuthContext, permission: str) -> None:
    """Trust-level authority only: School branding permissions and School workspaces never reach here."""
    if ctx.scope is ScopeType.SCHOOL:
        raise AccessDenied("A School workspace cannot use Trust branding administration.")
    resolve(session, ctx).require(permission, None)


def _today(session: Session, organization_id: int) -> date:
    return branding._branding_today(session, organization_id, None)


def _website(value: str | None) -> str | None:
    if value is None:
        return None
    clean = value.strip()
    if not clean:
        return None
    if not _URL.fullmatch(clean):
        raise InvalidInput("website must be an http or https address.")
    return clean


def _trust_contact(website: str | None) -> dict[str, Any] | None:
    clean = _website(website)
    return {"website": clean} if clean else None


def _validate_trust_logo(
    session: Session, organization_id: int, logo_version_id: int | None
) -> tuple[int | None, int | None]:
    if logo_version_id is None:
        return None, None
    row = session.execute(
        select(InstitutionalDocument, InstitutionalDocumentVersion)
        .join(
            InstitutionalDocumentVersion,
            (InstitutionalDocumentVersion.organization_id == InstitutionalDocument.organization_id)
            & (InstitutionalDocumentVersion.document_id == InstitutionalDocument.id),
        )
        .where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.TENANT.value,
            InstitutionalDocumentVersion.id == logo_version_id,
        )
    ).first()
    if row is None:
        raise NotFound("Logo version not found in this Trust.")
    doc, ver = row
    if doc.category != LOGO_CATEGORY or doc.status != "ACTIVE":
        raise InvalidInput("The logo must be a version of the active Trust logo document.")
    if ver.media_type not in LOGO_MEDIA_TYPES:
        raise InvalidInput("Logo version must be a valid PNG or JPEG asset.")
    require_consumable_version(ver.scan_status, purpose="a branding logo")
    return doc.id, ver.id


def _clean_fields(values: dict[str, Any]) -> dict[str, Any]:
    """Validate the presentation fields present in ``values`` (partial for an update)."""
    out: dict[str, Any] = {}
    if "display_name" in values:
        name = branding._clean_text(values["display_name"], "display_name", 160)
        if not name:
            raise InvalidInput("display_name is required.")
        out["profile_name"] = name
    for key, limit in (("secondary_display_name", 160), ("tagline", 200)):
        if key in values:
            out[key] = branding._clean_text(values[key], key, limit)
    for key in ("primary_color_hex", "secondary_color_hex", "accent_color_hex"):
        if key in values:
            out[key] = branding._validate_hex(values[key], key)
    for key in ("header_text", "footer_text"):
        if key in values:
            out[key] = branding._clean_text(values[key], key, 500)
    if "website" in values:
        out["contact_override_json"] = _trust_contact(values["website"])
    if "letterhead_json" in values:
        out["letterhead_json"] = branding._validate_letterhead(values["letterhead_json"])
    return out


def _check_period(effective_from: date, effective_to: date | None) -> None:
    if effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be after effective_from.")


def list_trust_profiles(session: Session, ctx: AuthContext, organization_id: int) -> list[InstitutionalBrandingProfile]:
    _authorize(session, ctx, "trust_branding.view")
    return list(
        session.scalars(
            select(InstitutionalBrandingProfile)
            .where(
                InstitutionalBrandingProfile.organization_id == organization_id,
                InstitutionalBrandingProfile.scope_type == ScopeType.TENANT.value,
            )
            .order_by(InstitutionalBrandingProfile.version_number.desc())
        ).all()
    )


def get_trust_profile(
    session: Session, ctx: AuthContext, organization_id: int, profile_id: int
) -> InstitutionalBrandingProfile:
    _authorize(session, ctx, "trust_branding.view")
    row = session.scalar(
        select(InstitutionalBrandingProfile).where(
            InstitutionalBrandingProfile.organization_id == organization_id,
            InstitutionalBrandingProfile.scope_type == ScopeType.TENANT.value,
            InstitutionalBrandingProfile.id == profile_id,
        )
    )
    if row is None:
        raise NotFound("Branding profile not found.")
    return row


def create_trust_profile(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    display_name: str,
    effective_from: date,
    change_reason: str,
    effective_to: date | None = None,
    logo_version_id: int | None = None,
    **optional: Any,
) -> InstitutionalBrandingProfile:
    """A new DRAFT version of the Trust branding. Nothing applies until it is activated."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_branding.manage")
    reason = branding._clean_text(change_reason, "change_reason", 500)
    if not reason:
        raise InvalidInput("change_reason is required.")
    _check_period(effective_from, effective_to)
    fields = _clean_fields({"display_name": display_name, **optional})
    doc_id, ver_id = _validate_trust_logo(session, organization_id, logo_version_id)
    latest = session.scalar(
        select(InstitutionalBrandingProfile.version_number)
        .where(
            InstitutionalBrandingProfile.organization_id == organization_id,
            InstitutionalBrandingProfile.scope_key == 0,
        )
        .order_by(InstitutionalBrandingProfile.version_number.desc())
        .limit(1)
        .with_for_update()
    )
    row = InstitutionalBrandingProfile(
        organization_id=organization_id,
        scope_type=ScopeType.TENANT.value,
        school_id=None,
        version_number=int(latest or 0) + 1,
        logo_document_id=doc_id,
        logo_version_id=ver_id,
        allow_school_override=True,
        effective_from=effective_from,
        effective_to=effective_to,
        status="DRAFT",
        change_reason=reason,
        created_by_user_id=ctx.actor_user_id,
        **fields,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session, ctx, "institutional_branding_profile.created", row,
        changes={"scope": "TRUST", "version_number": row.version_number, "fields": sorted(fields)},
    )
    return row


def update_trust_draft(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    profile_id: int,
    *,
    expected_row_version: int,
    values: dict[str, Any],
) -> InstitutionalBrandingProfile:
    """Edit a DRAFT in place. An activated version is never edited: a change is a new version."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_branding.manage")
    row = branding._lock_profile(session, organization_id, None, profile_id)
    if row.row_version != expected_row_version:
        raise Conflict("Branding profile was modified concurrently.")
    if row.status != "DRAFT":
        raise Conflict("Only a DRAFT branding profile can be edited; create a new version instead.")
    changed: dict[str, Any] = {}
    effective_from = values.get("effective_from", row.effective_from)
    effective_to = values["effective_to"] if "effective_to" in values else row.effective_to
    if effective_from is None:
        raise InvalidInput("effective_from cannot be cleared.")
    _check_period(effective_from, effective_to)
    clean = _clean_fields(values)
    if "logo_version_id" in values:
        doc_id, ver_id = _validate_trust_logo(session, organization_id, values["logo_version_id"])
        clean["logo_document_id"], clean["logo_version_id"] = doc_id, ver_id
    if "change_reason" in values:
        reason = branding._clean_text(values["change_reason"], "change_reason", 500)
        if not reason:
            raise InvalidInput("change_reason is required.")
        clean["change_reason"] = reason
    clean["effective_from"], clean["effective_to"] = effective_from, effective_to
    for key, value in clean.items():
        if getattr(row, key) != value:
            setattr(row, key, value)
            changed[key] = True
    if changed:
        row.row_version += 1
        session.flush()
        tenant_event(
            session, ctx, "institutional_branding_profile.updated", row,
            changes={"scope": "TRUST", "version_number": row.version_number, "fields": sorted(changed)},
        )
    return row


def activate_trust_profile(
    session: Session, ctx: AuthContext, organization_id: int, profile_id: int, *,
    expected_row_version: int, replace_active: bool = False,
) -> InstitutionalBrandingProfile:
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_branding.manage")
    return branding.activate_profile_in_scope(
        session, ctx, organization_id, None, profile_id,
        expected_row_version=expected_row_version, replace_active=replace_active,
    )


def retire_trust_profile(
    session: Session, ctx: AuthContext, organization_id: int, profile_id: int, *, expected_row_version: int
) -> InstitutionalBrandingProfile:
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_branding.manage")
    return branding.retire_profile_in_scope(
        session, ctx, organization_id, None, profile_id, expected_row_version=expected_row_version
    )


# ── Logo ─────────────────────────────────────────────────────────────────────────────────────


def _logo_document(session: Session, organization_id: int, *, lock: bool = False) -> InstitutionalDocument | None:
    query = (
        select(InstitutionalDocument)
        .where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.TENANT.value,
            InstitutionalDocument.category == LOGO_CATEGORY,
            InstitutionalDocument.status == "ACTIVE",
        )
        .order_by(InstitutionalDocument.id.desc())
        .limit(1)
    )
    return session.scalar(query.with_for_update() if lock else query)


def upload_logo(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    *,
    filename: str,
    media_type: str,
    data: bytes,
    change_reason: str,
) -> tuple[InstitutionalDocument, InstitutionalDocumentVersion]:
    """Store a PNG or JPEG as the next version of the Trust logo. The new version is only *available*: a branding
    version must reference it before it applies, so a rejected or failed upload changes nothing.

    The organization row is taken exclusively, before any read, so two first uploads are serialized and only
    one creates the logo document; the second finds it and appends a version. Uploads are rare, so briefly
    waiting for in-flight tenant work is acceptable."""
    lock_organization(session, organization_id, exclusive=True)
    _authorize(session, ctx, "trust_branding.manage")
    _, validated, _ = validate_upload_content(filename, media_type, data)
    if validated not in LOGO_MEDIA_TYPES:
        raise InvalidInput("The Trust logo must be a PNG or JPEG image.")
    reason = branding._clean_text(change_reason, "change_reason", 500)
    if not reason:
        raise InvalidInput("change_reason is required.")
    doc = _logo_document(session, organization_id, lock=True)
    if doc is None:
        doc = trust_docs.create_document(
            session, ctx, organization_id, category=LOGO_CATEGORY, title="Trust logo",
            permission="trust_branding.manage",
        )
    return trust_docs.upload_version(
        session, ctx, organization_id, doc.id, expected_row_version=doc.row_version,
        filename=filename, media_type=media_type, data=data, change_reason=reason,
        permission="trust_branding.manage",
    )


def list_logo_versions(session: Session, ctx: AuthContext, organization_id: int) -> list[dict[str, Any]]:
    _authorize(session, ctx, "trust_branding.view")
    rows = session.execute(
        select(InstitutionalDocumentVersion, InstitutionalDocument)
        .join(
            InstitutionalDocument,
            (InstitutionalDocument.organization_id == InstitutionalDocumentVersion.organization_id)
            & (InstitutionalDocument.id == InstitutionalDocumentVersion.document_id),
        )
        .where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.TENANT.value,
            InstitutionalDocument.category == LOGO_CATEGORY,
        )
        .order_by(InstitutionalDocumentVersion.id.desc())
    ).all()
    used = {
        r[0]
        for r in session.execute(
            select(InstitutionalBrandingProfile.logo_version_id).where(
                InstitutionalBrandingProfile.organization_id == organization_id,
                InstitutionalBrandingProfile.scope_type == ScopeType.TENANT.value,
                InstitutionalBrandingProfile.logo_version_id.is_not(None),
            )
        ).all()
    }
    return [
        {"document_id": d.id, "version_id": v.id, "version_number": v.version_number, "media_type": v.media_type,
         "file_size_bytes": v.file_size_bytes, "scan_status": v.scan_status, "uploaded_at": v.created_at,
         "change_reason": v.change_reason, "used_by_branding": v.id in used}
        for v, d in rows
    ]


def _read_version(session: Session, version: InstitutionalDocumentVersion) -> bytes:
    require_consumable_version(version.scan_status, purpose="download")
    raw = get_storage_backend().get_object(version.storage_key)
    if hashlib.sha256(raw).hexdigest() != version.sha256_hex:
        raise Conflict("Stored logo failed integrity checksum verification.")
    return raw


def download_logo(
    session: Session, ctx: AuthContext, organization_id: int, *, version_id: int | None = None
) -> tuple[InstitutionalDocumentVersion, bytes]:
    """The logo of the branding in effect today, or a chosen earlier version of the Trust logo."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_branding.view")
    if version_id is None:
        current = _active_profile(session, organization_id, None, _today(session, organization_id))
        version_id = current.logo_version_id if current is not None else None
        if version_id is None:
            raise NotFound("The Trust has no logo configured.")
    ver = session.scalar(
        select(InstitutionalDocumentVersion)
        .join(
            InstitutionalDocument,
            (InstitutionalDocument.organization_id == InstitutionalDocumentVersion.organization_id)
            & (InstitutionalDocument.id == InstitutionalDocumentVersion.document_id),
        )
        .where(
            InstitutionalDocumentVersion.organization_id == organization_id,
            InstitutionalDocumentVersion.id == version_id,
            InstitutionalDocument.scope_type == ScopeType.TENANT.value,
            InstitutionalDocument.category == LOGO_CATEGORY,
        )
    )
    if ver is None:
        raise NotFound("Logo version not found.")
    raw = _read_version(session, ver)
    doc = session.get(InstitutionalDocument, ver.document_id)
    tenant_event(session, ctx, "institutional_document.downloaded", doc,
                 changes={"version_number": ver.version_number, "via": "branding"})
    return ver, raw


# ── Resolution ───────────────────────────────────────────────────────────────────────────────


def _active_profile(
    session: Session, organization_id: int, school_id: int | None, on: date
) -> InstitutionalBrandingProfile | None:
    return session.scalar(
        select(InstitutionalBrandingProfile)
        .where(
            InstitutionalBrandingProfile.organization_id == organization_id,
            InstitutionalBrandingProfile.scope_key == (school_id or 0),
            InstitutionalBrandingProfile.status == "ACTIVE",
            InstitutionalBrandingProfile.effective_from <= on,
            (InstitutionalBrandingProfile.effective_to.is_(None)) | (InstitutionalBrandingProfile.effective_to > on),
        )
        .order_by(InstitutionalBrandingProfile.effective_from.desc())
        .limit(1)
    )


def _logo_ref(session: Session, organization_id: int, profile: InstitutionalBrandingProfile | None) -> dict[str, Any] | None:
    """The logo a profile points at, if it is still usable; an unusable asset reads as not configured."""
    if profile is None or profile.logo_version_id is None:
        return None
    ver = session.get(InstitutionalDocumentVersion, profile.logo_version_id)
    doc = session.get(InstitutionalDocument, profile.logo_document_id) if profile.logo_document_id else None
    if ver is None or doc is None or doc.status != "ACTIVE" or ver.scan_status == "REJECTED":
        return None
    return {"document_id": doc.id, "version_id": ver.id, "version_number": ver.version_number,
            "media_type": ver.media_type}


def _legal_identity(session: Session, org: Organization, on: date) -> dict[str, Any]:
    """Registered name, address and contact: from the legal profile revision in force, else the Organization."""
    legal = session.scalar(
        select(OrganizationLegalProfile)
        .where(
            OrganizationLegalProfile.organization_id == org.id,
            OrganizationLegalProfile.effective_from <= on,
            (OrganizationLegalProfile.effective_to.is_(None)) | (OrganizationLegalProfile.effective_to > on),
        )
        .order_by(OrganizationLegalProfile.revision_no.desc())
        .limit(1)
    )
    if legal is not None:
        lines = [x for x in (legal.office_line1, legal.office_line2) if x]
        tail = ", ".join(x for x in (legal.office_city, legal.office_state, legal.office_postal_code) if x)
        if tail:
            lines.append(tail)
        if lines:
            address, address_source = lines, "LEGAL_PROFILE"
        else:
            address, address_source = ([org.contact_address] if org.contact_address else []), "ORGANIZATION"
        return {"registered_name": legal.legal_name, "registered_name_source": "LEGAL_PROFILE",
                "legal_profile_id": legal.id, "address_lines": address, "address_source": address_source}
    return {"registered_name": org.legal_name, "registered_name_source": "ORGANIZATION", "legal_profile_id": None,
            "address_lines": [org.contact_address] if org.contact_address else [], "address_source": "ORGANIZATION"}


def _presentation(session: Session, organization_id: int, profile: InstitutionalBrandingProfile | None) -> dict[str, Any]:
    return {
        "logo": _logo_ref(session, organization_id, profile),
        "primary_color_hex": profile.primary_color_hex if profile else None,
        "secondary_color_hex": profile.secondary_color_hex if profile else None,
        "accent_color_hex": profile.accent_color_hex if profile else None,
        "tagline": profile.tagline if profile else None,
    }


def trust_identity(
    session: Session, ctx: AuthContext, organization_id: int, *, as_of: date | None = None
) -> dict[str, Any]:
    """Official institutional identity for future documents. Names, address and contact are read from the
    authoritative records; branding supplies only presentation. Nothing is stored or copied."""
    lock_organization(session, organization_id, exclusive=False)
    _authorize(session, ctx, "trust_branding.view")
    org = session.get(Organization, organization_id)
    if org is None:
        raise NotFound("Organization not found.")
    on = as_of or _today(session, organization_id)
    profile = _active_profile(session, organization_id, None, on)
    legal = _legal_identity(session, org, on)
    contact = (profile.contact_override_json or {}) if profile else {}
    return {
        "as_of": on,
        "branding_profile_id": profile.id if profile else None,
        "branding_version_number": profile.version_number if profile else None,
        "display_name": profile.profile_name if profile else org.display_name,
        "display_name_source": "BRANDING" if profile else "ORGANIZATION",
        "secondary_display_name": profile.secondary_display_name if profile else None,
        **legal,
        "telephone": org.contact_phone,
        "email": org.contact_email,
        "website": contact.get("website"),
        "header_text": profile.header_text if profile else None,
        "footer_text": profile.footer_text if profile else None,
        "letterhead": profile.letterhead_json if profile else None,
        **_presentation(session, organization_id, profile),
    }


@dataclass(frozen=True)
class SchoolBranding:
    values: dict[str, Any]
    sources: dict[str, str]
    identity: dict[str, Any]
    school_profile_id: int | None
    trust_profile_id: int | None
    as_of: date


def resolve_school_branding(
    session: Session, organization_id: int, school_id: int, on: date | None = None
) -> SchoolBranding:
    """School value first, then the Trust's, for presentation values only (logo, colours, tagline). The School's
    own legal identity, address, contact, header, footer and display name are never replaced by the Trust's."""
    school = _require_school(session, organization_id, school_id, require_active=False)
    on = on or branding._branding_today(session, organization_id, school_id)
    own = _active_profile(session, organization_id, school_id, on)
    trust = _active_profile(session, organization_id, None, on)
    own_values = _presentation(session, organization_id, own)
    trust_values = _presentation(session, organization_id, trust)
    values: dict[str, Any] = {}
    sources: dict[str, str] = {}
    for key in FALLBACK_FIELDS:
        if own_values[key] is not None:
            values[key], sources[key] = own_values[key], "SCHOOL"
        elif trust_values[key] is not None:
            values[key], sources[key] = trust_values[key], "TRUST"
        else:
            values[key], sources[key] = None, "NONE"
    contact = (own.contact_override_json or {}) if own else {}
    identity = {
        "legal_name": school.legal_name,
        "display_name": (own.official_title_override if own and own.official_title_override else school.display_name),
        "email": contact.get("email") or school.contact_email,
        "telephone": contact.get("phone") or school.contact_phone,
        "address": contact.get("address_lines") or ([school.contact_address] if school.contact_address else []),
        "website": contact.get("website"),
        "header_text": own.header_text if own else None,
        "footer_text": own.footer_text if own else None,
        "source": "SCHOOL",
    }
    return SchoolBranding(values, sources, identity, own.id if own else None, trust.id if trust else None, on)


def school_effective_branding(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int, *, as_of: date | None = None
) -> SchoolBranding:
    lock_organization(session, organization_id, exclusive=False)
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("branding.view", school_id)
    return resolve_school_branding(session, organization_id, school_id, as_of)


def school_effective_logo(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int
) -> tuple[InstitutionalDocumentVersion, bytes]:
    """Bytes of the logo that applies to a School, whether its own or inherited; needs only ``branding.view``."""
    result = school_effective_branding(session, ctx, organization_id, school_id)
    logo = result.values["logo"]
    if logo is None:
        raise NotFound("No logo is configured.")
    ver = session.get(InstitutionalDocumentVersion, logo["version_id"])
    return ver, _read_version(session, ver)
