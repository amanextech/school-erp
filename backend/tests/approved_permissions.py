"""The approved permission identities, by the workstream that introduced them (INT-07).

Tests compare the catalogue with these names, not with a number, so that an added, removed or
renamed permission fails visibly. Adding one here is a reviewed change.
"""

BASELINE_PERMISSIONS = frozenset({
    "academic.manage",
    "academic.view",
    "academic_calendar.manage",
    "academic_capacity.approve",
    "academic_progression.manage",
    "approval_policy.manage",
    "audit.view",
    "branding.manage",
    "branding.view",
    "campus.manage",
    "campus.manage_shared",
    "campus.view",
    "campus_assignment.manage",
    "committee.manage",
    "committee.view",
    "document.download",
    "document_requirement.manage",
    "document.manage",
    "document.verify",
    "document.view",
    "membership.invite_school",
    "membership.manage",
    "membership.view",
    "numbering.manage",
    "numbering.view",
    "organization.manage",
    "organization.view",
    "policy.manage",
    "policy.view",
    "privacy_request.manage",
    "privacy_request.view",
    "role.assign",
    "role.manage",
    "role.view",
    "school.administer",
    "school.create",
    "school.manage",
    "school.view",
    "school_principal.manage",
    "school_regulatory.manage",
    "school_regulatory.verify",
    "school_regulatory.view",
    "support_grant.authorize",
    "support_grant.view",
})

TRUST_FOUNDATION_PERMISSIONS = frozenset({
    "trust_branding.manage",
    "trust_branding.view",
    "trust_document.download",
    "trust_document.manage",
    "trust_document.view",
    "trust_governance.manage",
    "trust_governance.view",
    "trust_legal.manage",
    "trust_legal.verify",
    "trust_legal.view",
    "trust_template.manage",
    "trust_template.view",
})

STUDENT_FOUNDATION_PERMISSIONS = frozenset({
    "student.manage",
    "student.view",
    "student_academic.search",
    "student_capacity.view",
    "student_certificate.configure",
    "student_certificate.correct",
    "student_certificate.issue",
    "student_certificate.view",
    "student_consent.configure",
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
    "student_exchange.use",
    "student_government_id.manage",
    "student_government_id.reveal",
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
    "student_privacy.approve",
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
    "student_retention.approve",
    "student_retention.manage",
    "student_retention.view",
    "student_roster.view",
    "student_sensitive.manage",
    "student_sensitive.view",
    "student_subject.manage",
    "student_subject.view",
    "student_transfer.complete",
    "student_transfer.decide",
    "student_transfer.request",
    "student_transfer.view",
    "student_withdrawal.manage",
})

# Added by the RBAC foundation (migration 0044).
RBAC_PERMISSIONS = frozenset(
    {"access_admin.manage", "membership.remove_school", "school_lifecycle.manage"}
)

# Added by the teaching-assignment foundation (migration 0048).
TEACHING_PERMISSIONS = frozenset({"teaching_assignment.view", "teaching_assignment.manage"})

# Added for assisted account recovery (migration 0053, AUTH-BATCH-003-R1).
RECOVERY_PERMISSIONS = frozenset({"account_recovery.manage"})

APPROVED_PERMISSIONS = (
    BASELINE_PERMISSIONS
    | TRUST_FOUNDATION_PERMISSIONS
    | STUDENT_FOUNDATION_PERMISSIONS
    | RBAC_PERMISSIONS
    | TEACHING_PERMISSIONS
    | RECOVERY_PERMISSIONS
)
