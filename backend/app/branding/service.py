"""Services for SCH-030 (School Branding & Official Document Identity)."""

from __future__ import annotations

from datetime import date
import re
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.events import tenant_event
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.branding.models import InstitutionalBrandingProfile
from app.documents.models import InstitutionalDocument, InstitutionalDocumentVersion
from app.documents.storage import require_consumable_version
from app.errors import Conflict, InvalidInput, NotFound
from app.organizations.school_scope import enforce_school_context as _enforce_school_ctx, require_school as _require_school

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_LOGO_MEDIA_TYPES = frozenset({"image/png", "image/jpeg"})


def _intervals_overlap(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    if a_to is not None and a_to <= b_from:
        return False
    if b_to is not None and b_to <= a_from:
        return False
    return True


def _validate_hex(color: str | None, field: str) -> str | None:
    if color is None:
        return None
    clean = color.strip()
    if not _HEX_RE.fullmatch(clean):
        raise InvalidInput(f"{field} must be a 6-digit hex color like #1A2B3C.")
    return clean.upper()


_JSON_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")
_CONTACT_KEYS = frozenset({"phone", "email", "website", "address_lines"})
# Keys that would restate authoritative identity owned by the School record, the
# regulatory profile or affiliations. Branding is presentation only (F-48).
_IDENTITY_KEYS = frozenset(
    {
        "legal_name",
        "school_code",
        "registration_number",
        "affiliation_number",
        "udise_code",
        "board",
        "establishment_year",
        "school_name",
    }
)
_LETTERHEAD_LAYOUTS = frozenset({"STANDARD", "CENTERED", "LEFT_ALIGNED"})
_MAX_SIGNATORIES = 6


def _validate_flat_json(value: dict[str, Any] | None, field: str) -> dict[str, Any] | None:
    """Presentation JSON is a flat map of short strings, booleans or short string lists."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise InvalidInput(f"{field} must be an object.")
    if len(value) > 20:
        raise InvalidInput(f"{field} has too many keys.")
    clean: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not _JSON_KEY_RE.fullmatch(key):
            raise InvalidInput(f"{field} keys must be lower_snake_case identifiers.")
        if key in _IDENTITY_KEYS:
            raise InvalidInput(
                f"{field} cannot override authoritative School identity ('{key}'); maintain it on the School record."
            )
        if isinstance(item, bool):
            clean[key] = item
        elif isinstance(item, str):
            if len(item) > 300:
                raise InvalidInput(f"{field}.{key} is too long.")
            clean[key] = item.strip()
        elif isinstance(item, list) and all(isinstance(x, str) for x in item):
            if len(item) > 6 or any(len(x) > 200 for x in item):
                raise InvalidInput(f"{field}.{key} list is too long.")
            clean[key] = [x.strip() for x in item]
        else:
            raise InvalidInput(f"{field}.{key} must be text, a boolean or a list of text.")
    return clean


def _clean_text(value: str | None, field: str, limit: int) -> str | None:
    if value is None:
        return None
    clean = " ".join(value.split())
    if len(clean) > limit:
        raise InvalidInput(f"{field} must be at most {limit} characters.")
    if any(ord(ch) < 32 for ch in value.replace("\n", " ")):
        raise InvalidInput(f"{field} contains control characters.")
    return clean or None


def _validate_letterhead(value: dict[str, Any] | None) -> dict[str, Any] | None:
    clean = _validate_flat_json(value, "letterhead_json")
    if clean is not None and "layout" in clean:
        if not isinstance(clean["layout"], str) or clean["layout"].upper() not in _LETTERHEAD_LAYOUTS:
            raise InvalidInput("letterhead_json.layout must be STANDARD, CENTERED or LEFT_ALIGNED.")
        clean["layout"] = clean["layout"].upper()
    return clean


def _validate_contact(value: dict[str, Any] | None) -> dict[str, Any] | None:
    clean = _validate_flat_json(value, "contact_override_json")
    if clean is None:
        return None
    unknown = set(clean) - _CONTACT_KEYS
    if unknown:
        raise InvalidInput(
            "contact_override_json supports only phone, email, website and address_lines."
        )
    if "email" in clean and (not isinstance(clean["email"], str) or not _EMAIL_RE.fullmatch(clean["email"])):
        raise InvalidInput("contact_override_json.email is not a valid email address.")
    if "address_lines" in clean and not isinstance(clean["address_lines"], list):
        raise InvalidInput("contact_override_json.address_lines must be a list of text.")
    return clean


def _validate_signatories(
    session: Session, organization_id: int, school_id: int, value: list[dict[str, Any]] | None
) -> list[dict[str, Any]] | None:
    """Each signatory is a presentation name and designation, optionally referencing a
    committee appointment of this School. A reference confers no ERP privilege."""
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > _MAX_SIGNATORIES:
        raise InvalidInput(f"signatories_json must be a list of at most {_MAX_SIGNATORIES} entries.")
    clean: list[dict[str, Any]] = []
    for entry in value:
        if not isinstance(entry, dict) or set(entry) - {"name", "designation", "appointment_id"}:
            raise InvalidInput("Each signatory supports only name, designation and appointment_id.")
        name = entry.get("name")
        designation = entry.get("designation")
        if not isinstance(name, str) or not name.strip() or len(name) > 160:
            raise InvalidInput("Each signatory requires a name of at most 160 characters.")
        if not isinstance(designation, str) or not designation.strip() or len(designation) > 120:
            raise InvalidInput("Each signatory requires a designation of at most 120 characters.")
        item: dict[str, Any] = {"name": name.strip(), "designation": designation.strip()}
        appointment_id = entry.get("appointment_id")
        if appointment_id is not None:
            if not isinstance(appointment_id, int) or isinstance(appointment_id, bool):
                raise InvalidInput("signatory appointment_id must be an integer.")
            from app.governance.models import InstitutionalAppointment, InstitutionalBody

            found = session.scalar(
                select(InstitutionalAppointment.id)
                .join(
                    InstitutionalBody,
                    (InstitutionalBody.organization_id == InstitutionalAppointment.organization_id)
                    & (InstitutionalBody.id == InstitutionalAppointment.body_id),
                )
                .where(
                    InstitutionalAppointment.organization_id == organization_id,
                    InstitutionalAppointment.id == appointment_id,
                    InstitutionalAppointment.status == "ACTIVE",
                    InstitutionalBody.school_id == school_id,
                )
            )
            if found is None:
                raise InvalidInput("signatory appointment_id must reference an active appointment of this School.")
            item["appointment_id"] = appointment_id
        clean.append(item)
    return clean


def _validate_logo(
    session: Session,
    organization_id: int,
    school_id: int,
    logo_document_id: int | None,
    logo_version_id: int | None,
) -> tuple[int | None, int | None]:
    if logo_document_id is None:
        if logo_version_id is not None:
            raise InvalidInput("logo_version_id requires logo_document_id.")
        return None, None
    doc = session.scalar(
        select(InstitutionalDocument).where(
            InstitutionalDocument.organization_id == organization_id,
            InstitutionalDocument.scope_type == ScopeType.SCHOOL.value,
            InstitutionalDocument.school_id == school_id,
            InstitutionalDocument.id == logo_document_id,
        )
    )
    if doc is None:
        raise NotFound("Logo document not found in this School.")
    if doc.status != "ACTIVE" or doc.category != "BRAND_LOGO":
        raise InvalidInput("Logo document must be ACTIVE and have category BRAND_LOGO.")
    ver_id = logo_version_id or doc.current_version_id
    ver = session.scalar(
        select(InstitutionalDocumentVersion).where(
            InstitutionalDocumentVersion.organization_id == organization_id,
            InstitutionalDocumentVersion.document_id == doc.id,
            InstitutionalDocumentVersion.id == ver_id,
        )
    )
    if ver is None or ver.media_type not in _LOGO_MEDIA_TYPES:
        raise InvalidInput("Logo document version must be a valid PNG or JPEG asset.")
    require_consumable_version(ver.scan_status, purpose="a branding logo")
    return doc.id, ver.id


def list_school_branding_profiles(
    session: Session, ctx: AuthContext, organization_id: int, school_id: int
) -> list[InstitutionalBrandingProfile]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("branding.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)

    return list(
        session.scalars(
            select(InstitutionalBrandingProfile)
            .where(
                InstitutionalBrandingProfile.organization_id == organization_id,
                InstitutionalBrandingProfile.scope_type == ScopeType.SCHOOL.value,
                InstitutionalBrandingProfile.school_id == school_id,
            )
            .order_by(InstitutionalBrandingProfile.version_number.desc())
        ).all()
    )


def create_school_branding_profile(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    profile_name: str,
    official_title_override: str | None = None,
    primary_color_hex: str | None = None,
    secondary_color_hex: str | None = None,
    accent_color_hex: str | None = None,
    secondary_display_name: str | None = None,
    tagline: str | None = None,
    logo_document_id: int | None = None,
    logo_version_id: int | None = None,
    letterhead_json: dict[str, Any] | None = None,
    header_text: str | None = None,
    footer_text: str | None = None,
    contact_override_json: dict[str, Any] | None = None,
    signatories_json: list[dict[str, Any]] | None = None,
    effective_from: date,
    effective_to: date | None = None,
    change_reason: str,
) -> InstitutionalBrandingProfile:
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("branding.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    clean_name = profile_name.strip()
    clean_reason = change_reason.strip()
    if not clean_name or not clean_reason:
        raise InvalidInput("profile_name and change_reason are required.")
    if effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be after effective_from.")

    p_hex = _validate_hex(primary_color_hex, "primary_color_hex")
    s_hex = _validate_hex(secondary_color_hex, "secondary_color_hex")
    a_hex = _validate_hex(accent_color_hex, "accent_color_hex")
    second_name = _clean_text(secondary_display_name, "secondary_display_name", 160)
    clean_tagline = _clean_text(tagline, "tagline", 200)
    doc_id, ver_id = _validate_logo(session, organization_id, school_id, logo_document_id, logo_version_id)
    letterhead_json = _validate_letterhead(letterhead_json)
    contact_override_json = _validate_contact(contact_override_json)
    signatories_json = _validate_signatories(session, organization_id, school_id, signatories_json)

    max_ver = session.scalar(
        select(func.coalesce(func.max(InstitutionalBrandingProfile.version_number), 0))
        .where(
            InstitutionalBrandingProfile.organization_id == organization_id,
            InstitutionalBrandingProfile.scope_key == school_id,
        )
        .with_for_update()
    )
    row = InstitutionalBrandingProfile(
        organization_id=organization_id,
        scope_type=ScopeType.SCHOOL.value,
        school_id=school_id,
        version_number=int(max_ver or 0) + 1,
        profile_name=clean_name,
        official_title_override=official_title_override.strip() if official_title_override else None,
        primary_color_hex=p_hex,
        secondary_color_hex=s_hex,
        accent_color_hex=a_hex,
        secondary_display_name=second_name,
        tagline=clean_tagline,
        logo_document_id=doc_id,
        logo_version_id=ver_id,
        letterhead_json=letterhead_json,
        header_text=header_text.strip() if header_text else None,
        footer_text=footer_text.strip() if footer_text else None,
        contact_override_json=contact_override_json,
        signatories_json=signatories_json,
        allow_school_override=True,
        effective_from=effective_from,
        effective_to=effective_to,
        status="DRAFT",
        change_reason=clean_reason,
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_branding_profile.created",
        row,
        changes={"school_id": school_id, "version_number": row.version_number},
    )
    return row


def _branding_today(session: Session, organization_id: int, school_id: int | None) -> date:
    from app.organizations.models import Organization
    from app.organizations.timezones import local_date_for_timezone

    school = _require_school(session, organization_id, school_id, require_active=False) if school_id else None
    org = session.get(Organization, organization_id)
    zone = (school.timezone if school is not None else None) or (org.timezone if org else None) or "Asia/Kolkata"
    return local_date_for_timezone(zone)


def _lock_profile(
    session: Session, organization_id: int, school_id: int | None, profile_id: int
) -> InstitutionalBrandingProfile:
    """The profile row of one scope: a School, or (``school_id`` None) the Trust (TRUST-019)."""
    row = session.scalar(
        select(InstitutionalBrandingProfile)
        .where(
            InstitutionalBrandingProfile.organization_id == organization_id,
            InstitutionalBrandingProfile.scope_type
            == (ScopeType.SCHOOL.value if school_id is not None else ScopeType.TENANT.value),
            InstitutionalBrandingProfile.school_id == school_id
            if school_id is not None
            else InstitutionalBrandingProfile.school_id.is_(None),
            InstitutionalBrandingProfile.id == profile_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Branding profile not found.")
    return row


def activate_school_branding_profile(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    profile_id: int,
    *,
    expected_row_version: int,
    replace_active: bool = False,
) -> InstitutionalBrandingProfile:
    """Activate a DRAFT profile. With ``replace_active`` an ACTIVE profile that started
    earlier is succeeded from the new profile's effective_from: its effective_to is set
    to that date (half-open), so its past applicability and identity are preserved and
    periods never overlap (F-48). Replacement cannot start in the past."""
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("branding.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)
    return activate_profile_in_scope(
        session, ctx, organization_id, school_id, profile_id,
        expected_row_version=expected_row_version, replace_active=replace_active,
    )


def activate_profile_in_scope(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int | None,
    profile_id: int,
    *,
    expected_row_version: int,
    replace_active: bool = False,
) -> InstitutionalBrandingProfile:
    """The activation rules, shared by School and Trust (``school_id`` None). The caller has authorized."""
    row = _lock_profile(session, organization_id, school_id, profile_id)
    if row.row_version != expected_row_version:
        raise Conflict("Branding profile was modified concurrently.")
    if row.status != "DRAFT":
        raise Conflict("Only DRAFT branding profiles can be activated.")
    if row.logo_version_id is not None:
        ver = session.get(InstitutionalDocumentVersion, row.logo_version_id)
        if ver is not None:
            require_consumable_version(ver.scan_status, purpose="a branding logo")

    peers = session.scalars(
        select(InstitutionalBrandingProfile)
        .where(
            InstitutionalBrandingProfile.organization_id == organization_id,
            InstitutionalBrandingProfile.scope_key == (school_id or 0),
            InstitutionalBrandingProfile.status == "ACTIVE",
            InstitutionalBrandingProfile.id != row.id,
        )
        .with_for_update()
    ).all()
    overlapping = [
        p for p in peers if _intervals_overlap(p.effective_from, p.effective_to, row.effective_from, row.effective_to)
    ]
    replaced: list[int] = []
    if overlapping:
        if not replace_active:
            raise Conflict("An active branding profile already covers an overlapping effective period.")
        today = _branding_today(session, organization_id, school_id)
        if row.effective_from < today:
            raise Conflict("A replacement branding profile cannot take effect in the past.")
        for peer in overlapping:
            if peer.effective_from >= row.effective_from:
                raise Conflict(
                    "Replacement must start after the active profile it succeeds; retire a future profile instead."
                )
            if row.effective_to is not None and (peer.effective_to is None or peer.effective_to > row.effective_to):
                raise Conflict("A replacement must cover the remainder of the profile it succeeds.")
        for peer in overlapping:  # ACTIVE periods never overlap, so this is one profile
            row.replaces_profile_id = peer.id
            row.replaced_effective_to = peer.effective_to
            peer.effective_to = row.effective_from
            peer.row_version += 1
            replaced.append(peer.id)

    row.status = "ACTIVE"
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_branding_profile.activated",
        row,
        changes={"status": "ACTIVE", "version_number": row.version_number, "replaced_profile_ids": replaced},
    )
    return row


def retire_school_branding_profile(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    profile_id: int,
    *,
    expected_row_version: int,
) -> InstitutionalBrandingProfile:
    """Withdraw a DRAFT, or an ACTIVE profile that has not yet taken effect. A profile that
    has applied is ended only by replacement, so its historical identity stays resolvable."""
    lock_organization(session, organization_id, exclusive=False)  # F-49: before any read
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("branding.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)
    return retire_profile_in_scope(
        session, ctx, organization_id, school_id, profile_id, expected_row_version=expected_row_version
    )


def retire_profile_in_scope(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int | None,
    profile_id: int,
    *,
    expected_row_version: int,
) -> InstitutionalBrandingProfile:
    """The retirement rules, shared by School and Trust (``school_id`` None). The caller has authorized."""
    row = _lock_profile(session, organization_id, school_id, profile_id)
    if row.row_version != expected_row_version:
        raise Conflict("Branding profile was modified concurrently.")
    if row.status == "RETIRED":
        raise Conflict("Branding profile is already retired.")
    if row.status == "ACTIVE" and row.effective_from <= _branding_today(session, organization_id, school_id):
        raise Conflict("A branding profile that has taken effect is ended by activating a replacement.")
    if row.status == "ACTIVE":
        successor = session.scalar(
            select(InstitutionalBrandingProfile.id)
            .where(
                InstitutionalBrandingProfile.organization_id == organization_id,
                InstitutionalBrandingProfile.replaces_profile_id == row.id,
                InstitutionalBrandingProfile.status == "ACTIVE",
            )
            .with_for_update()
        )
        if successor is not None:
            raise Conflict("Retire the later replacement of this branding profile first.")
        if row.replaces_profile_id is not None:
            # D-05: give the predecessor back the period the withdrawn replacement had taken.
            predecessor = _lock_profile(session, organization_id, school_id, row.replaces_profile_id)
            if predecessor.status == "ACTIVE" and predecessor.effective_to == row.effective_from:
                predecessor.effective_to = row.replaced_effective_to
                predecessor.row_version += 1
    row.status = "RETIRED"
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "institutional_branding_profile.retired",
        row,
        changes={"status": "RETIRED", "version_number": row.version_number},
    )
    return row
