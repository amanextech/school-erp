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
    "school.administer": ("Change a school's code or status", False),
    "campus.view": ("View campuses and school-campus history", True),
    "campus.manage": ("Add and change campuses", False),
    "campus_assignment.manage": ("Assign, end and cancel school-campus use", False),
    "membership.view": ("View members", True),
    "membership.invite_school": ("Invite staff into an assigned school", True),
    "membership.manage": ("Add, suspend and remove members", False),
    "role.view": ("View roles and who holds them", True),
    "role.manage": ("Define roles and their permissions", False),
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

# Support can look at and repair structure. It can never change who has access.
SUPPORT_GRANTABLE = frozenset(
    {
        "organization.view",
        "school.view",
        "school.manage",
        "campus.view",
        "campus.manage",
        "campus_assignment.manage",
        "role.view",
    }
)

# The one protected role, created with every organization and holding everything.
SUPER_ADMIN_ROLE_CODE = "TENANT_SUPER_ADMIN"
