"""Centralized technical module catalogue (RBAC-025 / AC-025-01..10).

Technical modules are independent of role names, role templates, designations, permissions,
and commercial package pricing. Commercial packages map to one or more technical modules
as metadata only.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ModuleDefinition:
    module_code: str
    display_name: str
    description: str
    is_mandatory: bool
    commercial_package_code: str | None = None


CORE_AUTH = "CORE_AUTH"
TRUST_FOUNDATION = "TRUST_FOUNDATION"
SCHOOL_FOUNDATION = "SCHOOL_FOUNDATION"
RBAC_GOVERNANCE = "RBAC_GOVERNANCE"
PLATFORM_ADMIN = "PLATFORM_ADMIN"
STUDENT_MANAGEMENT = "STUDENT_MANAGEMENT"
STUDENT_FEES = "STUDENT_FEES"

# Commercial package metadata (approved: Student Management + Student Fees sold together;
# Admissions packaging remains UNDECIDED and is intentionally excluded).
PACKAGE_STUDENT_SUITE = "STUDENT_SUITE"

MODULE_CATALOGUE: tuple[ModuleDefinition, ...] = (
    ModuleDefinition(
        module_code=CORE_AUTH,
        display_name="Authentication & Account Management",
        description="Login, sessions, passwords, OTP, recovery, and account security.",
        is_mandatory=True,
    ),
    ModuleDefinition(
        module_code=TRUST_FOUNDATION,
        display_name="Trust Foundation",
        description="Organization profile, legal identity, governance, branding, and policies.",
        is_mandatory=True,
    ),
    ModuleDefinition(
        module_code=SCHOOL_FOUNDATION,
        display_name="School Foundation",
        description="Schools, campuses, academic structures, calendars, capacity, and documents.",
        is_mandatory=True,
    ),
    ModuleDefinition(
        module_code=RBAC_GOVERNANCE,
        display_name="Authorization & Governance",
        description="Roles, templates, individual overrides, delegations, SoD, approvals, and audit.",
        is_mandatory=True,
    ),
    ModuleDefinition(
        module_code=PLATFORM_ADMIN,
        display_name="Platform Administration",
        description="Platform operator registry, support access grants, emergency suspension, and entitlements.",
        is_mandatory=True,
    ),
    ModuleDefinition(
        module_code=STUDENT_MANAGEMENT,
        display_name="Student Management",
        description="Student profiles, register, enrollment, lifecycle, transfers, certificates, and reports.",
        is_mandatory=False,
        commercial_package_code=PACKAGE_STUDENT_SUITE,
    ),
    ModuleDefinition(
        module_code=STUDENT_FEES,
        display_name="Student Fees",
        description="Student fee structures, invoicing, collections, and fee reporting (separate technical module).",
        is_mandatory=False,
        commercial_package_code=PACKAGE_STUDENT_SUITE,
    ),
)

MODULES_BY_CODE: dict[str, ModuleDefinition] = {m.module_code: m for m in MODULE_CATALOGUE}
MANDATORY_MODULES: frozenset[str] = frozenset(m.module_code for m in MODULE_CATALOGUE if m.is_mandatory)
OPTIONAL_MODULES: frozenset[str] = frozenset(m.module_code for m in MODULE_CATALOGUE if not m.is_mandatory)

# Explicit allow-list of recognized privacy, retention, and consent compliance permissions that
# remain available after normal commercial expiry (AC-025-66 / AC-R1-24 / AC-R1-25).
# Broad prefix matching is intentionally NOT used so future operational permissions can never
# accidentally inherit an expiry exemption.
EXPIRY_EXEMPT_PERMISSIONS: frozenset[str] = frozenset(
    {
        "student_consent.view",
        "student_consent.record",
        "student_consent.configure",
        "student_privacy.view",
        "student_privacy.submit",
        "student_privacy.review",
        "student_privacy.approve",
        "student_retention.view",
        "student_retention.manage",
        "student_retention.approve",
    }
)


_GOVERNANCE_RESOURCES = frozenset({"role", "access_admin", "approval_policy", "membership", "audit"})


def module_for_permission(code: str) -> str:
    """The technical module a permission belongs to. Only Student Management permissions are
    in an optional module today; the rest classify mandatory foundation areas."""
    resource = code.split(".", 1)[0]
    if resource.startswith("student"):
        return STUDENT_MANAGEMENT
    if resource in _GOVERNANCE_RESOURCES:
        return RBAC_GOVERNANCE
    if resource.startswith("trust_") or resource in ("organization", "privacy_request"):
        return TRUST_FOUNDATION
    if resource == "support_grant":
        return PLATFORM_ADMIN
    return SCHOOL_FOUNDATION


# Operations under these also need the module at the other School of a transfer
# (students/lifecycle.py: request, decide and complete).
PARTNER_SCHOOL_PERMISSIONS: frozenset[str] = frozenset(
    {"student_transfer.request", "student_transfer.decide", "student_transfer.complete"}
)


def is_expiry_exempt_permission(permission: str | tuple[str, ...]) -> bool:
    codes = (permission,) if isinstance(permission, str) else permission
    return bool(codes) and all(c in EXPIRY_EXEMPT_PERMISSIONS for c in codes)
