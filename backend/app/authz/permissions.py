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
    "school.administer": ("Change a school's code or historical operational records", True),
    "school_lifecycle.manage": ("Activate or deactivate a school (Trust-level governance)", False),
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
    # SCH-029-R1: defining what is required is policy, not document handling. Not in the Principal bundle.
    "document_requirement.manage": ("Define, activate, supersede and retire compliance document requirements", True),
    "branding.view": ("View institutional branding profiles", True),
    "branding.manage": ("Manage and activate institutional branding profiles", True),
    "numbering.view": ("View reference-number schemes and non-consuming previews", True),
    "numbering.manage": ("Configure and activate reference-number schemes", True),
    "membership.view": ("View members", True),
    "membership.invite_school": ("Invite staff into an assigned school", True),
    "membership.remove_school": ("Remove staff assignments from an assigned school", True),
    "membership.manage": ("Add, suspend and remove members", True),
    "account_recovery.manage": ("Verify and approve assisted account recovery", True),
    "role.view": ("View roles and who holds them", True),
    "role.manage": ("Define roles and their permissions", True),
    "role.assign": ("Give and withdraw roles, within one's own permissions", True),
    "access_admin.manage": ("Appoint and remove permission administrators (holders of role.manage or role.assign)", False),
    "support_grant.view": ("View support access granted to the vendor", False),
    "support_grant.authorize": ("Grant and revoke vendor support access", False),
    "audit.view": ("View the audit and security history", True),
    # PRIVACY-001: requests addressed to the organization as Data Fiduciary.
    "privacy_request.view": ("View data-rights and grievance requests", False),
    "privacy_request.manage": ("Handle data-rights and grievance requests", False),
    # --- STUDENT FOUNDATION (ASUS workstream; keep this block together for integration) ---
    "student.view": ("View students and their personal details", True),
    "student.manage": ("Create students and change their personal details", True),
    "student_sensitive.view": ("View a student's sensitive personal details", True),
    "student_sensitive.manage": ("Change a student's sensitive personal details", True),
    "student_identity.correct": ("Correct a student's identity attributes with a recorded reason", True),
    "student_document.view": ("View student document metadata", True),
    "student_document.manage": ("Upload, version and retire student documents", True),
    "student_document.download": ("Download student document file bytes", True),
    "student_document.verify": ("Record verification status on student documents", True),
    "student_duplicate.review": ("Review and decide possible duplicate students", True),
    "student_relationship.view": ("View parents, guardians and emergency contacts of students", True),
    "student_relationship.manage": ("Maintain related persons, guardian relationships and emergency contacts", True),
    "student_relationship.verify": ("Record verification of a guardian relationship", True),
    "student_identifier.view": ("View student admission and GR numbers and register entries", True),
    "student_identifier.allocate": ("Issue admission and GR numbers from the school's numbering schemes", True),
    "student_identifier.correct": ("Correct or manually issue a student's admission or GR number with a recorded reason", True),
    "student_register.manage": ("Establish, finalize and record exit references on General Register entries", True),
    "student_register.decide": ("Set the school's GR rule for returning students and decide individual cases", True),
    "student_enrollment.view": ("View a student's current academic enrollment and list the students enrolled in a year", True),
    "student_enrollment.manage": ("Enroll a student in an academic year, change its administrative details and end it", True),
    "student_enrollment.history": ("View a student's earlier enrollments and placement history", True),
    "student_placement.manage": ("Place a student in a class, stream, section and campus and change that placement", True),
    "student_academic.search": ("Search students by academic year, enrollment status, class, section, stream and campus", True),
    "student_subject.view": ("View the subjects a student takes in an enrollment", True),
    "student_subject.manage": ("Assign, change and end a student's subjects", True),
    "student_eligibility.evaluate": ("Evaluate whether a student may enter or activate an enrollment", True),
    "student_eligibility.manage": ("Configure the school's own enrollment eligibility rules", True),
    "student_eligibility.exception": ("Record or revoke an exception to a school eligibility rule for one enrollment", True),
    "student_capacity.view": ("See approved capacity and the seats taken or reserved in an academic year", True),
    "student_roster.view": ("View academic rosters by year, class, section, stream and campus, now or as of a date", True),
    "student_transfer.view": ("View student transfer requests that involve the school", True),
    "student_transfer.request": ("Request, or cancel the request for, a transfer of a student to another school of the trust", True),
    "student_transfer.decide": ("Accept or reject an incoming student transfer for the destination school", True),
    "student_transfer.complete": ("Complete an accepted transfer: close the source record and open the destination record", True),
    "student_promotion.preview": ("Preview and prepare a bulk promotion of students into the next academic year", True),
    "student_promotion.review": ("Approve or reject a promotion that needs review, with a recorded reason", True),
    "student_promotion.execute": ("Execute a prepared promotion batch (creates planned enrollments)", True),
    "student_withdrawal.manage": ("Withdraw a student from the school with a leaving date and reason", True),
    "student_certificate.view": ("View issued leaving and transfer certificates and their versions", True),
    "student_certificate.issue": ("Issue a leaving or transfer certificate for a student who has left the school", True),
    "student_certificate.correct": ("Correct, reissue or void an issued certificate with a recorded reason", True),
    "student_certificate.configure": ("Configure and approve the school's certificate formats", True),
    "student_readmission.manage": ("Readmit a student who has left the school, with a recorded decision", True),
    "student_lifecycle.view": ("View a student's lifecycle history at the school (transfers, withdrawals, certificates, readmissions)", True),
    "student_import.view": ("View student import jobs and their row outcomes at the school", True),
    "student_import.upload": ("Upload a student file and prepare an import preview", True),
    "student_import.execute": ("Approve and execute a prepared student import", True),
    "student_history.view": ("View a student's consolidated institutional history at the school", True),
    "student_match.search": ("Search for masked possible matches of a student in other schools of the trust", True),
    "student_match.review": ("Review and decide possible cross-school identity matches", True),
    "student_relationship.contact_view": ("See unmasked guardian and emergency-contact details", True),
    "student_consent.view": ("View student consent purposes and recorded consent decisions", True),
    "student_consent.record": ("Record, change or withdraw a student's consent decision", True),
    "student_consent.configure": ("Configure the school's student data processing purposes and grounds", True),
    "student_privacy.view": ("View student privacy requests", True),
    "student_privacy.submit": ("Register a student privacy request on behalf of a requester", True),
    "student_privacy.review": ("Verify, prepare decisions on and complete student privacy requests", True),
    "student_privacy.approve": ("Approve or return a consequential student privacy decision prepared by someone else", True),
    "student_retention.view": ("View retention policies, holds and retention evaluations", True),
    "student_retention.manage": ("Prepare retention policies and place or release holds", True),
    "student_retention.approve": ("Approve or reject a retention policy prepared by someone else", True),
    "student_report.view": ("View student reports and the student dashboard for the school", True),
    "student_report.export": ("Export a student report as a file (also needs the report's own view permissions)", True),
    "student_government_id.view": ("View government student identifiers, masked, and their correction history", True),
    "student_government_id.reveal": ("See government student identifier values unmasked", True),
    "student_government_id.manage": ("Record, correct and verify government student identifiers and define their types", True),
    "student_regulatory.manage": ("Define, activate and evaluate regulatory mappings of student information", True),
    "student_exchange.use": ("Export and validate student data through the versioned exchange contracts", True),
    # --- END STUDENT FOUNDATION ---
    # RBAC-014-R2-S1 (migration 0048). Manage lets a holder give a teacher assignment-based
    # access that the holder need not have.
    "teaching_assignment.view": ("View teaching assignments", True),
    "teaching_assignment.manage": ("Assign teachers to classes and subjects", True),
}

ALL = frozenset(CATALOGUE)
SCHOOL_APPLICABLE = frozenset(code for code, (_, school) in CATALOGUE.items() if school)

# Reserved governance permissions that only a Trust Super Admin may grant or handle.
RESERVED_GOVERNANCE = frozenset({"school_principal.manage", "access_admin.manage"})

# Permissions that establish permission-administration authority (RBAC-023 carryover).
ACCESS_ADMIN_PERMISSIONS = frozenset({"role.manage", "role.assign"})

# Centralized classification of governed approval and protected decision permissions
# (RBAC-IMPL-003-R2, AC-R2-01..05). Cannot be delegated via GENERAL_PERMISSION (temporary or
# continuing) or ACTING_AUTHORITY. Active ApprovalPolicyRule.approve_permission entries are
# additionally enforced dynamically at grant time in app.authz.delegations.
GOVERNED_APPROVAL_PERMISSIONS = frozenset(
    {
        "academic_capacity.approve",
        "student_register.decide",
        "student_transfer.decide",
        "student_privacy.approve",
        "student_retention.approve",
    }
)

# Permissions that open data otherwise withheld from holders of the ordinary view permission.
SENSITIVE_DATA_PERMISSIONS = frozenset(
    {
        "student_sensitive.view",
        "student_sensitive.manage",
        "student_government_id.reveal",
        "student_relationship.contact_view",
        "teaching_assignment.manage",
    }
)

# Exercised only from a person's own roles or overrides, so delegating them is refused.
INDEPENDENT_ONLY_PERMISSIONS = frozenset({"teaching_assignment.manage", "account_recovery.manage"})


def describe_permission(code: str, governed_by_rule: frozenset[str] = frozenset()) -> dict:
    """Classification from the controls that are actually enforced. Eligibility describes
    the permission, never whether a particular person may delegate it.

    ``governed_by_rule`` are the approve permissions of the organization's active approval
    policy rules, which delegation treats as governed.
    """
    school = code in SCHOOL_APPLICABLE
    governed = code in GOVERNED_APPROVAL_PERMISSIONS or code in governed_by_rule
    if code in RESERVED_GOVERNANCE or code in INDEPENDENT_ONLY_PERMISSIONS or governed:
        general = "PROHIBITED"
    elif code in ACCESS_ADMIN_PERMISSIONS:
        general = "REQUIRES_ACCESS_ADMIN_MANAGE"
    else:
        general = "ELIGIBLE"
    return {
        "scope_applicability": "SCHOOL_APPLICABLE" if school else "TRUST_ONLY",
        "protected_governance": code in RESERVED_GOVERNANCE,
        "access_administration": code in ACCESS_ADMIN_PERMISSIONS,
        "sensitive_data": code in SENSITIVE_DATA_PERMISSIONS,
        "governed_approval": governed,
        "general_delegation": general,
        "acting_authority_eligible": bool(
            school
            and general != "PROHIBITED"
            and code not in ACCESS_ADMIN_PERMISSIONS
        ),
        "approval_delegation": "UNDER_APPROVAL_POLICY" if governed else "NOT_APPLICABLE",
    }


# Single authoritative default operational permission bundle for the SCHOOL_PRINCIPAL template
# (RBAC-006 / RBAC-007, reconciled under RBAC-IMPL-001-R2). Excludes Trust-only permissions,
# membership.manage, school_lifecycle.manage, student_government_id.reveal,
# student_privacy.approve, student_sensitive.manage, student_consent.configure,
# student_retention.approve, and student_exchange.use. Retains student_sensitive.view.
DEFAULT_PRINCIPAL_PERMISSIONS: frozenset[str] = frozenset(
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
        "academic_capacity.approve",
        "policy.view",
        "policy.manage",
        # Own-School approval rules only: a School grant never reaches Trust rules (SCH-014).
        "approval_policy.manage",
        "membership.view",
        "membership.invite_school",
        "membership.remove_school",
        "role.view",
        "role.manage",
        "role.assign",
        "audit.view",
        "school_regulatory.view",
        "school_regulatory.manage",
        "school_regulatory.verify",
        "committee.view",
        "committee.manage",
        "document.view",
        "document.manage",
        "document.download",
        "document.verify",
        "document_requirement.manage",
        "branding.view",
        "branding.manage",
        "numbering.view",
        "numbering.manage",
        "student.view",
        "student.manage",
        "student_sensitive.view",
        "student_identity.correct",
        "student_document.view",
        "student_document.manage",
        "student_document.download",
        "student_document.verify",
        "student_duplicate.review",
        "student_relationship.view",
        "student_relationship.manage",
        "student_relationship.verify",
        "student_relationship.contact_view",
        "student_identifier.view",
        "student_identifier.allocate",
        "student_identifier.correct",
        "student_register.manage",
        "student_register.decide",
        "student_enrollment.view",
        "student_enrollment.manage",
        "student_enrollment.history",
        "student_placement.manage",
        "student_academic.search",
        "student_subject.view",
        "student_subject.manage",
        "student_eligibility.evaluate",
        "student_eligibility.manage",
        "student_eligibility.exception",
        "student_capacity.view",
        "student_roster.view",
        "student_transfer.view",
        "student_transfer.request",
        "student_transfer.decide",
        "student_transfer.complete",
        "student_promotion.preview",
        "student_promotion.review",
        "student_promotion.execute",
        "student_withdrawal.manage",
        "student_certificate.view",
        "student_certificate.issue",
        "student_certificate.correct",
        "student_certificate.configure",
        "student_readmission.manage",
        "student_lifecycle.view",
        "student_import.view",
        "student_import.upload",
        "student_import.execute",
        "student_history.view",
        "student_match.search",
        "student_match.review",
        "student_consent.view",
        "student_consent.record",
        "student_privacy.view",
        "student_privacy.submit",
        "student_privacy.review",
        "student_retention.view",
        "student_retention.manage",
        "student_report.view",
        "student_report.export",
        "student_government_id.view",
        "student_government_id.manage",
        "student_regulatory.manage",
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
