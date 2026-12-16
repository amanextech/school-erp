"""Services for SCH-031: strictly validated numbering schemes, previews, and locked allocation."""

from __future__ import annotations

from datetime import date
import re

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.academics.models import AcademicYear

from app.audit.events import tenant_event
from app.authz import permissions as permission_catalogue
from app.authz.access import lock_organization, resolve
from app.authz.context import AuthContext, ScopeType
from app.errors import Conflict, InvalidInput, NotFound
from app.numbering.models import (
    REFERENCE_TYPES,
    RESET_POLICIES,
    NumberingAllocation,
    NumberingCounter,
    NumberingScheme,
)
from app.organizations.models import Organization, School
from app.organizations.timezones import local_date_for_timezone
from app.organizations.school_scope import enforce_school_context as _enforce_school_ctx, require_school as _require_school

ALLOWED_FORMAT_TOKENS = frozenset(
    {"{PREFIX}", "{SUFFIX}", "{SEQ}", "{YYYY}", "{YY}", "{AY}", "{SCHOOL_CODE}"}
)
_TOKEN_RE = re.compile(r"\{[A-Za-z0-9_]+\}")
_SAFE_PATTERN_RE = re.compile(r"^[A-Za-z0-9\-_/{}]+$")
# Literal prefix/suffix text: the same safe characters as a pattern, without braces.
_SAFE_LITERAL_RE = re.compile(r"^[A-Za-z0-9\-_/]*$")
_SEPARATORS = frozenset("-_/")
MAX_REFERENCE_LENGTH = 120
_DUPLICATE_KEY = 1062
# Worst-case widths used for the creation-time rendered-length check (F-37).
_WORST_SEQ_DIGITS = 12
_WORST_AY_LENGTH = 40  # academic_year.year_code is VARCHAR(40)


def _intervals_overlap(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    if a_to is not None and a_to <= b_from:
        return False
    if b_to is not None and b_to <= a_from:
        return False
    return True


def _lock_school_schemes(session: Session, organization_id: int, school_id: int) -> None:
    """Serialize scheme lifecycle writers of one School (lock order: organization, then School)."""
    session.scalar(
        select(School.id)
        .where(School.organization_id == organization_id, School.id == school_id)
        .with_for_update()
    )


def validate_format_pattern(pattern: str) -> str:
    clean = pattern.strip()
    if not clean or len(clean) > 120:
        raise InvalidInput("format_pattern must be 1..120 characters.")
    if not _SAFE_PATTERN_RE.fullmatch(clean):
        raise InvalidInput("format_pattern contains unsupported characters.")
    tokens = _TOKEN_RE.findall(clean)
    for tok in tokens:
        if tok not in ALLOWED_FORMAT_TOKENS:
            raise InvalidInput(f"Unsupported format token: {tok}.")
    if tokens.count("{SEQ}") != 1:
        raise InvalidInput("format_pattern must contain {SEQ} exactly once.")
    # Ensure no unmatched braces remain outside valid tokens.
    stripped = _TOKEN_RE.sub("", clean)
    if "{" in stripped or "}" in stripped:
        raise InvalidInput("format_pattern contains malformed braces.")
    return clean


def _check_seq_delimited(pattern: str, prefix: str, suffix: str) -> None:
    """{SEQ} must be delimited so values from one counter can never be read as another's.

    The neighbour on each side must be the pattern edge, a separator (- _ /), a letter,
    or {PREFIX}/{SUFFIX} whose literal text does not touch {SEQ} with a digit. Adjacent
    date, academic-year or school-code tokens can merge digit runs (``{YYYY}{SEQ}``) and
    are refused (F-06 / F-37).
    """
    start = pattern.index("{SEQ}")
    end = start + len("{SEQ}")

    def neighbour_ok(text: str, side: str) -> bool:
        if not text:
            return True
        if side == "before":
            tok = next((t for t in ALLOWED_FORMAT_TOKENS if text.endswith(t)), None)
            if tok is None:
                return not text[-1].isdigit()
            if tok == "{PREFIX}":
                return prefix == "" and neighbour_ok(text[: -len(tok)], side) or (
                    prefix != "" and not prefix[-1].isdigit()
                )
            return False
        tok = next((t for t in ALLOWED_FORMAT_TOKENS if text.startswith(t)), None)
        if tok is None:
            return not text[0].isdigit()
        if tok == "{SUFFIX}":
            return suffix == "" and neighbour_ok(text[len(tok):], side) or (
                suffix != "" and not suffix[0].isdigit()
            )
        return False

    if not neighbour_ok(pattern[:start], "before") or not neighbour_ok(pattern[end:], "after"):
        raise InvalidInput(
            "{SEQ} must be separated from digits and from {YYYY}/{YY}/{AY}/{SCHOOL_CODE} "
            "by a separator or a non-digit literal, so that reference values stay unambiguous."
        )


def worst_case_length(pattern: str, *, prefix: str, suffix: str, padding_width: int, school_code: str) -> int:
    widths = {
        "{PREFIX}": len(prefix),
        "{SUFFIX}": len(suffix),
        "{SEQ}": max(padding_width, _WORST_SEQ_DIGITS),
        "{YYYY}": 4,
        "{YY}": 2,
        "{AY}": _WORST_AY_LENGTH,
        "{SCHOOL_CODE}": len(school_code),
    }
    return len(_TOKEN_RE.sub("", pattern)) + sum(widths[t] for t in _TOKEN_RE.findall(pattern))


def resolve_academic_year(
    session: Session,
    organization_id: int,
    school_id: int,
    academic_year_code: str | None,
    *,
    as_of: date,
    required: bool,
) -> AcademicYear | None:
    """Bind an academic-year reference to the School's real academic year (F-06 / F-37)."""
    clean = academic_year_code.strip().upper() if academic_year_code else ""
    if not clean:
        if required:
            raise InvalidInput("academic_year_code is required by this numbering scheme.")
        return None
    year = session.scalar(
        select(AcademicYear).where(
            AcademicYear.organization_id == organization_id,
            AcademicYear.school_id == school_id,
            AcademicYear.year_code == clean,
        )
    )
    if year is None:
        raise InvalidInput("academic_year_code does not identify an academic year of this School.")
    if not (year.starts_on <= as_of <= year.ends_on):
        raise InvalidInput("as_of is outside the referenced academic year.")
    return year


def format_reference_number(
    scheme: NumberingScheme,
    sequence_number: int,
    *,
    school_code: str,
    as_of: date,
    academic_year_code: str | None = None,
) -> str:
    seq_str = str(sequence_number).zfill(scheme.padding_width)
    replacements = {
        "{PREFIX}": scheme.prefix,
        "{SUFFIX}": scheme.suffix,
        "{SEQ}": seq_str,
        "{YYYY}": f"{as_of.year:04d}",
        "{YY}": f"{as_of.year % 100:02d}",
        "{AY}": academic_year_code.strip().upper() if academic_year_code else "",
        "{SCHOOL_CODE}": school_code,
    }
    out = _TOKEN_RE.sub(lambda m: replacements[m.group(0)], scheme.format_pattern)
    if "{AY}" in scheme.format_pattern and not academic_year_code:
        raise InvalidInput("academic_year_code is required by this numbering scheme.")
    if len(out) > MAX_REFERENCE_LENGTH:
        raise InvalidInput("Formatted reference number exceeds maximum 120 characters.")
    return out


def resolve_reset_scope_key(scheme: NumberingScheme, *, as_of: date, academic_year: AcademicYear | None = None) -> str:
    """Reset period identity. Academic years are identified by their id, never by
    truncated or calendar-derived text, so two academic years starting in the same
    calendar year can never share a period (F-06 section 16)."""
    if scheme.reset_policy == "NEVER":
        return "GLOBAL"
    if scheme.reset_policy == "CALENDAR_YEAR":
        return f"CY_{as_of.year:04d}"
    if academic_year is None:
        raise InvalidInput("academic_year_code is required for ACADEMIC_YEAR reset_policy.")
    return f"AY_{academic_year.id}"


def _needs_academic_year(scheme: NumberingScheme) -> bool:
    return scheme.reset_policy == "ACADEMIC_YEAR" or "{AY}" in scheme.format_pattern


def _lock_counter(
    session: Session, organization_id: int, school_id: int, reference_type: str, reset_key: str, scheme: NumberingScheme
) -> NumberingCounter:
    """Get-or-create the logical counter without a duplicate-key race (NR-08).

    Uses a SAVEPOINT-guarded INSERT (requiring INSERT privilege only, preserving
    column-restricted UPDATE grants) followed by SELECT .. FOR UPDATE.
    """
    existing = session.scalar(
        select(NumberingCounter)
        .where(
            NumberingCounter.organization_id == organization_id,
            NumberingCounter.scope_key == school_id,
            NumberingCounter.reference_type == reference_type,
            NumberingCounter.reset_scope_key == reset_key,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if existing is not None:
        return existing

    try:
        with session.begin_nested():
            session.add(
                NumberingCounter(
                    organization_id=organization_id,
                    scope_key=school_id,
                    reference_type=reference_type,
                    scheme_id=scheme.id,
                    reset_scope_key=reset_key,
                    next_number=scheme.start_number,
                    row_version=1,
                )
            )
            session.flush()
    except IntegrityError as error:
        # Only the expected "another transaction initialized it first" outcome is absorbed.
        if getattr(error.orig, "args", (None,))[0] != _DUPLICATE_KEY:
            raise

    counter = session.scalar(
        select(NumberingCounter)
        .where(
            NumberingCounter.organization_id == organization_id,
            NumberingCounter.scope_key == school_id,
            NumberingCounter.reference_type == reference_type,
            NumberingCounter.reset_scope_key == reset_key,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if counter is None:
        raise Conflict("The sequence counter could not be initialized; retry the request.")
    return counter


def list_numbering_schemes(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    reference_type: str | None = None,
) -> list[NumberingScheme]:
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("numbering.view", school_id)
    _require_school(session, organization_id, school_id, require_active=False)

    stmt = select(NumberingScheme).where(
        NumberingScheme.organization_id == organization_id,
        NumberingScheme.scope_type == ScopeType.SCHOOL.value,
        NumberingScheme.school_id == school_id,
    )
    if reference_type is not None:
        stmt = stmt.where(NumberingScheme.reference_type == reference_type.strip().upper())
    return list(
        session.scalars(
            stmt.order_by(NumberingScheme.scheme_code, NumberingScheme.version_number.desc())
        ).all()
    )


def create_numbering_scheme(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    scheme_code: str,
    reference_type: str,
    prefix: str = "",
    suffix: str = "",
    padding_width: int = 4,
    start_number: int = 1,
    format_pattern: str,
    reset_policy: str = "NEVER",
    effective_from: date,
    effective_to: date | None = None,
) -> NumberingScheme:
    _enforce_school_ctx(ctx, school_id)
    # F-49: shared organization lock before the first read, so a concurrent revocation
    # either waits for this change or is seen by it (established tenant-change pattern).
    lock_organization(session, organization_id, exclusive=False)
    resolve(session, ctx).require("numbering.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)

    clean_code = scheme_code.strip().upper()
    clean_type = reference_type.strip().upper()
    clean_reset = reset_policy.strip().upper()
    if not clean_code:
        raise InvalidInput("scheme_code is required.")
    if clean_type not in REFERENCE_TYPES:
        raise InvalidInput("Invalid reference_type.")
    if clean_reset not in RESET_POLICIES:
        raise InvalidInput("Invalid reset_policy.")
    if padding_width < 1 or padding_width > 12:
        raise InvalidInput("padding_width must be between 1 and 12.")
    if start_number < 1:
        raise InvalidInput("start_number must be at least 1.")
    if effective_to is not None and effective_to <= effective_from:
        raise InvalidInput("effective_to must be after effective_from.")
    if len(clean_code) > 40:
        raise InvalidInput("scheme_code must not exceed 40 characters.")
    clean_pattern = validate_format_pattern(format_pattern)
    clean_prefix = prefix.strip()
    clean_suffix = suffix.strip()
    if "{" in clean_prefix or "}" in clean_prefix or "{" in clean_suffix or "}" in clean_suffix:
        raise InvalidInput("prefix and suffix must not contain '{' or '}' token delimiters.")
    if len(clean_prefix) > 32 or len(clean_suffix) > 32:
        raise InvalidInput("prefix and suffix must not exceed 32 characters.")
    if not _SAFE_LITERAL_RE.fullmatch(clean_prefix) or not _SAFE_LITERAL_RE.fullmatch(clean_suffix):
        raise InvalidInput("prefix and suffix may contain only letters, digits, '-', '_' and '/'.")
    if (clean_prefix and "{PREFIX}" not in clean_pattern) or (clean_suffix and "{SUFFIX}" not in clean_pattern):
        raise InvalidInput("A non-empty prefix or suffix must appear in format_pattern.")
    # An academic-year period can only be told apart by the academic year itself:
    # {YYYY}/{YY} collide when two academic years start in one calendar year (section 16).
    if clean_reset == "ACADEMIC_YEAR" and "{AY}" not in clean_pattern:
        raise InvalidInput("ACADEMIC_YEAR reset_policy requires {AY} in format_pattern.")
    if clean_reset == "CALENDAR_YEAR" and not any(t in clean_pattern for t in ("{YYYY}", "{YY}")):
        raise InvalidInput(
            "CALENDAR_YEAR reset_policy requires {YYYY} or {YY} in format_pattern."
        )

    _check_seq_delimited(clean_pattern, clean_prefix, clean_suffix)
    school = _require_school(session, organization_id, school_id)
    if (
        worst_case_length(
            clean_pattern,
            prefix=clean_prefix,
            suffix=clean_suffix,
            padding_width=padding_width,
            school_code=school.school_code,
        )
        > MAX_REFERENCE_LENGTH
    ):
        raise InvalidInput("format_pattern can render values longer than 120 characters.")

    # NR-08: every version of one scheme_code keeps the same reference purpose, so a
    # new version can never merge two unrelated sequences.
    prior_types = set(
        session.scalars(
            select(NumberingScheme.reference_type)
            .where(
                NumberingScheme.organization_id == organization_id,
                NumberingScheme.scope_key == school_id,
                NumberingScheme.scheme_code == clean_code,
            )
            .with_for_update()
        ).all()
    )
    if prior_types and prior_types != {clean_type}:
        raise Conflict("Versions of a numbering scheme must keep the same reference_type.")

    max_ver = session.scalar(
        select(func.coalesce(func.max(NumberingScheme.version_number), 0))
        .where(
            NumberingScheme.organization_id == organization_id,
            NumberingScheme.scope_key == school_id,
            NumberingScheme.scheme_code == clean_code,
        )
        .with_for_update()
    )
    row = NumberingScheme(
        organization_id=organization_id,
        scope_type=ScopeType.SCHOOL.value,
        school_id=school_id,
        scheme_code=clean_code,
        reference_type=clean_type,
        version_number=int(max_ver or 0) + 1,
        prefix=clean_prefix,
        suffix=clean_suffix,
        padding_width=padding_width,
        start_number=start_number,
        format_pattern=clean_pattern,
        reset_policy=clean_reset,
        effective_from=effective_from,
        effective_to=effective_to,
        status="DRAFT",
        created_by_user_id=ctx.actor_user_id,
    )
    session.add(row)
    session.flush()
    tenant_event(
        session,
        ctx,
        "numbering_scheme.created",
        row,
        changes={"scheme_code": clean_code, "reference_type": clean_type, "version": row.version_number},
    )
    return row


def activate_numbering_scheme(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    scheme_id: int,
    *,
    expected_row_version: int,
) -> NumberingScheme:
    _enforce_school_ctx(ctx, school_id)
    # F-49: shared organization lock before the first read, so a concurrent revocation
    # either waits for this change or is seen by it (established tenant-change pattern).
    lock_organization(session, organization_id, exclusive=False)
    resolve(session, ctx).require("numbering.manage", school_id)
    _require_school(session, organization_id, school_id, require_active=True)
    _lock_school_schemes(session, organization_id, school_id)

    row = session.scalar(
        select(NumberingScheme)
        .where(
            NumberingScheme.organization_id == organization_id,
            NumberingScheme.scope_type == ScopeType.SCHOOL.value,
            NumberingScheme.school_id == school_id,
            NumberingScheme.id == scheme_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Numbering scheme not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Numbering scheme was modified concurrently.")
    if row.status != "DRAFT":
        raise Conflict("Only DRAFT numbering schemes can be activated.")

    peers = session.scalars(
        select(NumberingScheme)
        .where(
            NumberingScheme.organization_id == organization_id,
            NumberingScheme.scope_key == school_id,
            NumberingScheme.reference_type == row.reference_type,
            NumberingScheme.status == "ACTIVE",
            NumberingScheme.id != row.id,
        )
        .with_for_update()
    ).all()
    for peer in peers:
        if _intervals_overlap(peer.effective_from, peer.effective_to, row.effective_from, row.effective_to):
            raise Conflict("An active numbering scheme already covers this reference_type and period.")
    # Activation compatibility (F-06): all schemes of one reference purpose share one
    # counter per reset period. A different reset policy would start counters under
    # other period keys that can render values already issued, so it is refused rather
    # than resolved by skipping numbers (changing it is a Product Owner policy, P-10).
    # Only schemes that are in force, or that have issued numbers, constrain the reset policy;
    # one withdrawn before issuing anything does not.
    issued = session.scalars(
        select(NumberingScheme.reset_policy)
        .join(
            NumberingAllocation,
            (NumberingAllocation.organization_id == NumberingScheme.organization_id)
            & (NumberingAllocation.scheme_id == NumberingScheme.id),
        )
        .where(
            NumberingScheme.organization_id == organization_id,
            NumberingScheme.scope_key == school_id,
            NumberingScheme.reference_type == row.reference_type,
        )
        .distinct()
    ).all()
    policies = {p.reset_policy for p in peers} | set(issued)
    if policies and policies != {row.reset_policy}:
        raise Conflict(
            "Another activated scheme for this reference_type uses a different reset_policy; "
            "changing the reset policy of a reference sequence is not supported."
        )
    if row.reset_policy == "NEVER":
        counter = session.scalar(
            select(NumberingCounter).where(
                NumberingCounter.organization_id == organization_id,
                NumberingCounter.scope_key == school_id,
                NumberingCounter.reference_type == row.reference_type,
                NumberingCounter.reset_scope_key == "GLOBAL",
            )
        )
        if counter is not None and "{AY}" not in row.format_pattern:
            school = _require_school(session, organization_id, school_id)
            seq = max(counter.next_number, row.start_number)
            nxt = format_reference_number(
                row, seq, school_code=school.school_code, as_of=max(row.effective_from, date.today())
            )
            if session.scalar(
                select(NumberingAllocation.id).where(
                    NumberingAllocation.organization_id == organization_id,
                    NumberingAllocation.school_id == school_id,
                    NumberingAllocation.reference_type == row.reference_type,
                    NumberingAllocation.allocated_value == nxt,
                )
            ) is not None:
                raise Conflict(f"This scheme would issue '{nxt}', which was already allocated.")

    row.status = "ACTIVE"
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "numbering_scheme.activated",
        row,
        changes={"scheme_code": row.scheme_code, "status": "ACTIVE"},
    )
    return row


def retire_numbering_scheme(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    scheme_id: int,
    *,
    expected_row_version: int,
    effective_to: date | None = None,
) -> NumberingScheme:
    """End a scheme so that a successor can take over (D-04).

    ``effective_to`` is the first day the scheme no longer applies (default: today in the School).
    A scheme never in force is withdrawn. A scheme in force keeps its past period and stays ACTIVE
    until a future end date. Counters and allocations are never touched, so a successor continues
    the same sequence.
    """
    _enforce_school_ctx(ctx, school_id)
    lock_organization(session, organization_id, exclusive=False)
    resolve(session, ctx).require("numbering.manage", school_id)
    school = _require_school(session, organization_id, school_id, require_active=True)
    _lock_school_schemes(session, organization_id, school_id)

    row = session.scalar(
        select(NumberingScheme)
        .where(
            NumberingScheme.organization_id == organization_id,
            NumberingScheme.scope_type == ScopeType.SCHOOL.value,
            NumberingScheme.school_id == school_id,
            NumberingScheme.id == scheme_id,
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("Numbering scheme not found.")
    if row.row_version != expected_row_version:
        raise Conflict("Numbering scheme was modified concurrently.")
    if row.status == "RETIRED":
        raise Conflict("Numbering scheme is already retired.")

    organization = session.get(Organization, organization_id)
    today = local_date_for_timezone(school.timezone or organization.timezone)
    end = effective_to if effective_to is not None else today
    if end < today:
        raise InvalidInput("effective_to cannot be in the past; past applicability is preserved.")

    # Withdrawn outright only if it would never have applied: a draft, or an end on or before
    # its first day.
    if row.status == "DRAFT" or end <= row.effective_from:
        issued = session.scalar(
            select(NumberingAllocation.id)
            .where(
                NumberingAllocation.organization_id == organization_id,
                NumberingAllocation.scheme_id == row.id,
            )
            .limit(1)
        )
        if issued is None:
            row.status = "RETIRED"
        elif row.status == "ACTIVE":
            raise Conflict("The scheme has already issued numbers; end it from a later date.")
    if row.status == "ACTIVE":
        if row.effective_to is not None and end > row.effective_to:
            raise Conflict("An end date can only be moved earlier.")
        row.effective_to = end
        if end <= today:
            row.status = "RETIRED"
    row.row_version += 1
    session.flush()
    tenant_event(
        session,
        ctx,
        "numbering_scheme.retired",
        row,
        changes={"scheme_code": row.scheme_code, "status": row.status, "effective_to": row.effective_to},
    )
    return row


def preview_reference_number(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    scheme_id: int,
    *,
    as_of: date,
    academic_year_code: str | None = None,
) -> dict[str, object]:
    """Strictly read-only non-consuming preview of the next reference number."""
    _enforce_school_ctx(ctx, school_id)
    resolve(session, ctx).require("numbering.view", school_id)
    school = _require_school(session, organization_id, school_id, require_active=False)

    scheme = session.scalar(
        select(NumberingScheme).where(
            NumberingScheme.organization_id == organization_id,
            NumberingScheme.scope_type == ScopeType.SCHOOL.value,
            NumberingScheme.school_id == school_id,
            NumberingScheme.id == scheme_id,
        )
    )
    if scheme is None:
        raise NotFound("Numbering scheme not found.")
    year = resolve_academic_year(
        session, organization_id, school_id, academic_year_code, as_of=as_of, required=_needs_academic_year(scheme)
    )
    reset_key = resolve_reset_scope_key(scheme, as_of=as_of, academic_year=year)
    counter = session.scalar(
        select(NumberingCounter).where(
            NumberingCounter.organization_id == organization_id,
            NumberingCounter.scope_key == school_id,
            NumberingCounter.reference_type == scheme.reference_type,
            NumberingCounter.reset_scope_key == reset_key,
        )
    )
    next_seq = max(counter.next_number, scheme.start_number) if counter is not None else scheme.start_number
    sample = format_reference_number(
        scheme,
        next_seq,
        school_code=school.school_code,
        as_of=as_of,
        academic_year_code=year.year_code if year is not None else None,
    )
    return {
        "scheme_id": scheme.id,
        "reset_scope_key": reset_key,
        "next_sequence_number": next_seq,
        "preview_value": sample,
    }


def allocate_reference_number(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    scheme_id: int,
    idempotency_key: str,
    resource_kind: str,
    resource_id: int | None = None,
    as_of: date,
    academic_year_code: str | None = None,
    authorizing_permission: str,
) -> NumberingAllocation:
    """Internal concurrency-safe reference-number allocation engine (no public API).

    Caller contract (F-37): the calling business service names the institutional
    permission that authorizes issuing the reference (for example its own ``*.manage``
    action); it must be a catalogue permission and the actor must hold it at the School.
    The caller owns the transaction. Allocation is idempotent per (School,
    reference_type, idempotency_key) and never skips or reuses numbers: a rendered
    collision is refused with a Conflict that names the value (never a silent skip).
    """
    _enforce_school_ctx(ctx, school_id)
    if authorizing_permission not in permission_catalogue.ALL or authorizing_permission.endswith(".view"):
        raise InvalidInput("authorizing_permission must be a catalogue action permission.")
    lock_organization(session, organization_id, exclusive=False)
    resolve(session, ctx).require(authorizing_permission, school_id)
    school = _require_school(session, organization_id, school_id, require_active=True)

    clean_idem = idempotency_key.strip()
    if not clean_idem or len(clean_idem) > 64:
        raise InvalidInput("idempotency_key must be 1-64 characters.")
    clean_kind = resource_kind.strip()
    if not clean_kind or len(clean_kind) > 40:
        raise InvalidInput("resource_kind must be 1-40 characters.")

    scheme = session.scalar(
        select(NumberingScheme)
        .where(
            NumberingScheme.organization_id == organization_id,
            NumberingScheme.scope_type == ScopeType.SCHOOL.value,
            NumberingScheme.school_id == school_id,
            NumberingScheme.id == scheme_id,
        )
        .with_for_update()
    )
    if scheme is None:
        raise NotFound("Numbering scheme not found.")

    year = resolve_academic_year(
        session, organization_id, school_id, academic_year_code, as_of=as_of, required=_needs_academic_year(scheme)
    )
    clean_ay = year.year_code if year is not None else None
    reset_key = resolve_reset_scope_key(scheme, as_of=as_of, academic_year=year)
    existing = session.scalar(
        select(NumberingAllocation).where(
            NumberingAllocation.organization_id == organization_id,
            NumberingAllocation.school_id == school_id,
            NumberingAllocation.reference_type == scheme.reference_type,
            NumberingAllocation.idempotency_key == clean_idem,
        )
    )
    if existing is not None:
        if (
            existing.scheme_id != scheme.id
            or existing.reset_scope_key != reset_key
            or existing.as_of_date != as_of
            or existing.academic_year_code != clean_ay
            or existing.resource_kind != clean_kind
            or existing.resource_id != resource_id
        ):
            raise Conflict("idempotency_key was already used with different allocation parameters.")
        return existing

    if scheme.status != "ACTIVE":
        raise Conflict("Numbering scheme is not ACTIVE.")
    if as_of < scheme.effective_from or (scheme.effective_to is not None and as_of >= scheme.effective_to):
        raise Conflict("Numbering scheme is not effective for the requested date.")

    counter = _lock_counter(session, organization_id, school_id, scheme.reference_type, reset_key, scheme)
    seq = max(counter.next_number, scheme.start_number)
    allocated_val = format_reference_number(
        scheme,
        seq,
        school_code=school.school_code,
        as_of=as_of,
        academic_year_code=clean_ay,
    )
    dup_val = session.scalar(
        select(NumberingAllocation.id).where(
            NumberingAllocation.organization_id == organization_id,
            NumberingAllocation.school_id == school_id,
            NumberingAllocation.reference_type == scheme.reference_type,
            NumberingAllocation.allocated_value == allocated_val,
        )
    )
    if dup_val is not None:
        raise Conflict(
            f"Scheme would issue '{allocated_val}', which was already allocated for "
            f"{scheme.reference_type}; activate a distinguishable scheme version."
        )
    counter.next_number = seq + 1
    counter.scheme_id = scheme.id
    counter.row_version += 1

    alloc = NumberingAllocation(
        organization_id=organization_id,
        school_id=school_id,
        scheme_id=scheme.id,
        reference_type=scheme.reference_type,
        scheme_version_number=scheme.version_number,
        reset_scope_key=reset_key,
        as_of_date=as_of,
        academic_year_code=clean_ay,
        sequence_number=seq,
        allocated_value=allocated_val,
        idempotency_key=clean_idem,
        resource_kind=clean_kind,
        resource_id=resource_id,
        status="ALLOCATED",
        allocated_by_user_id=ctx.actor_user_id,
    )
    session.add(alloc)
    session.flush()
    tenant_event(
        session,
        ctx,
        "numbering_allocation.created",
        alloc,
        changes={"scheme_id": scheme.id, "allocated_value": allocated_val, "authorized_by": authorizing_permission},
    )
    return alloc
