"""The permission catalogue.

Permissions are part of the product: they are added by a release (and seeded by a
migration), never created by a customer. Roles, which customers do manage, group
them. No code decides anything from a role's name.
"""

from __future__ import annotations

# code -> (description, whether it can be held for a single school)
CATALOGUE: dict[str, tuple[str, bool]] = {
    "organization.view": ("View the organization", True),
    "organization.manage": ("Change organization details", False),
    "school.view": ("View schools", True),
    "school.create": ("Add a school", False),
    "school.manage": ("Change a school's names and contact details", True),
    "school.administer": ("Change a school's code or status", True),
    "school_principal.manage": ("Appoint and remove a school's governing Principal", False),
    "campus.view": ("View campuses and school-campus history", True),
    "campus.manage": ("Add and change campuses", True),
    "campus.manage_shared": ("Change shared campuses and their lifecycle", False),
    "campus_assignment.manage": ("Assign, end and cancel school-campus use", True),
    "academic.view": ("View academic structure, years, calendars and templates", True),
    "academic.manage": ("Manage academic configurations, templates, hierarchy, departments and streams", True),
    "academic_calendar.manage": ("Manage academic years, terms and calendar entries", True),
    "academic_progression.manage": ("Configure academic class progression and promotion rules", True),
    "academic_capacity.approve": ("Approve or retire approved academic capacity plans", True),
    "policy.view": ("View institutional policies, settings and approval policies", True),
    "policy.manage": ("Create, edit, activate and retire institutional policies and settings", True),
    "approval_policy.manage": ("Configure and activate school or trust approval policies", True),
    # TRUST-015: the organization's own legal identity and statutory identifiers (Trust level only).
    "trust_legal.view": ("View the organization's legal entity profile and statutory identifiers (masked)", False),
    "trust_legal.manage": ("Record legal entity amendments and manage statutory identifiers", False),
    "trust_legal.verify": ("Record verification of the legal entity profile and statutory identifiers", False),
    # TRUST-016: the Trust governance register (Trust level only; never held for one School).
    "trust_governance.view": ("View the Trust governance register: governing bodies, members and appointments", False),
    "trust_governance.manage": ("Manage the Trust governance register: governing bodies, members and appointments", False),
    # TRUST-018: Trust-owned academic templates (Trust level only; School adoption uses academic.manage).
    # TRUST-019: Trust branding and official institutional identity (Trust level only; School branding.* grants nothing here).
    "trust_branding.view": ("View Trust branding, official institutional identity and the Trust logo", False),
    "trust_branding.manage": ("Manage, activate and retire Trust branding and upload the Trust logo", False),
    "trust_template.view": ("View Trust-owned academic templates and their adoption history", False),
    "trust_template.manage": ("Create, edit, publish and retire Trust-owned academic templates", False),
    # TRUST-017: the Trust document register (Trust level only; separate from the School document permissions).
    "trust_document.view": ("View the Trust document register and its metadata (not file content)", False),
    "trust_document.manage": ("Record, update, renew, link, replace and retire Trust documents", False),
    "trust_document.download": ("Download Trust document file content, including earlier versions", False),
    "school_regulatory.view": ("View school statutory profile, external identifiers and affiliations", True),
    "school_regulatory.manage": ("Manage school statutory profile, external identifiers and affiliations", True),
    "school_regulatory.verify": ("Record verification status on school regulatory and affiliation records", True),
    "committee.view": ("View school committees and appointment register", True),
    "committee.manage": ("Manage school committees and committee appointments", True),
    "document.view": ("View institutional document metadata and compliance register", True),
    "document.manage": ("Upload, version, link and retire institutional documents", True),
    "document.download": ("Download institutional document file bytes", True),
    "document.verify": ("Record verification status on compliance documents", True),
    "branding.view": ("View institutional branding profiles", True),
    "branding.manage": ("Manage and activate institutional branding profiles", True),
    "numbering.view": ("View reference-number schemes and non-consuming previews", True),
    "numbering.manage": ("Configure and activate reference-number schemes", True),
    "membership.view": ("View members", True),
    "membership.invite_school": ("Invite staff into an assigned school", True),
    "membership.manage": ("Add, suspend and remove members", True),
    "role.view": ("View roles and who holds them", True),
    "role.manage": ("Define roles and their permissions", True),
    "role.assign": ("Give and withdraw roles, within one's own permissions", True),
    "support_grant.view": ("View support access granted to the vendor", False),
    "support_grant.authorize": ("Grant and revoke vendor support access", False),
    "audit.view": ("View the audit and security history", True),
    # PRIVACY-001: requests addressed to the organization as Data Fiduciary.
    "privacy_request.view": ("View data-rights and grievance requests", False),
    "privacy_request.manage": ("Handle data-rights and grievance requests", False),
}

ALL = frozenset(CATALOGUE)
SCHOOL_APPLICABLE = frozenset(code for code, (_, school) in CATALOGUE.items() if school)

# Reserved governance permissions that only a Trust Super Admin may grant or handle.
RESERVED_GOVERNANCE = frozenset({"school_principal.manage"})

# Recommended default operational permission bundle for an autonomous School Principal.
DEFAULT_PRINCIPAL_PERMISSIONS = frozenset(
    {
        "organization.view",
        "school.view",
        "school.manage",
        "school.administer",
        "campus.view",
        "campus.manage",
        "campus_assignment.manage",
        "academic.view",
        "academic.manage",
        "academic_calendar.manage",
        "academic_progression.manage",
        "policy.view",
        "policy.manage",
        "approval_policy.manage",
        "membership.view",
        "membership.invite_school",
        "membership.manage",
        "role.view",
        "role.manage",
        "role.assign",
        "audit.view",
    }
)

# Support can look at and repair structure. It can never change who has access.
SUPPORT_GRANTABLE = frozenset(
    {
        "organization.view",
        "school.view",
        "school.manage",
        "campus.view",
        "campus.manage",
        "campus_assignment.manage",
        "academic.view",
        "policy.view",
        "school_regulatory.view",
        "committee.view",
        "branding.view",
        "numbering.view",
        "role.view",
    }
)

# The one protected role, created with every organization and holding everything.
SUPER_ADMIN_ROLE_CODE = "TENANT_SUPER_ADMIN"


def is_inactive_school_readable(code: str) -> bool:
    """Return True if a permission is read-only and remains usable on an INACTIVE school."""
    return code.endswith(".view") or code == "document.download"
