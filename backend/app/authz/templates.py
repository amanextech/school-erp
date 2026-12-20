"""Product-provided default role template definitions (RBAC-006 / RBAC-007).

Single source of truth shared by migration ``0044`` and backend services.
Templates are read-only starting points; institutions copy them into independent,
customizable ``role`` rows. No business-role name is ever checked at runtime.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.authz.permissions import CATALOGUE, DEFAULT_PRINCIPAL_PERMISSIONS


@dataclass(frozen=True)
class RoleTemplateSpec:
    template_code: str
    display_name: str
    description: str
    scope_type: str  # "SCHOOL" or "TENANT"
    version: int
    permissions: frozenset[str]


_SCHOOL_PRINCIPAL_PERMISSIONS = frozenset(
    {
        # Organization & School (School-local only; school_lifecycle.manage is Trust-only)
        "organization.view",
        "school.view",
        "school.manage",
        "school.administer",
        # Campuses & facilities
        "campus.view",
        "campus.manage",
        "campus_assignment.manage",
        # Academics & capacity (ordinary approval authority; mandatory Trust rules still apply)
        "academic.view",
        "academic.manage",
        "academic_calendar.manage",
        "academic_progression.manage",
        "academic_capacity.approve",
        # Policies (approval_policy.manage is disabled by default per DEC-RBAC-001 / RBAC-007)
        "policy.view",
        "policy.manage",
        # School-local staff & role administration (NOT Trust-wide membership.manage)
        "membership.view",
        "membership.invite_school",
        "membership.remove_school",
        "role.view",
        "role.manage",
        "role.assign",
        "audit.view",
        # Regulatory, committees, documents, branding, numbering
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
        # Student Foundation ordinary operations
        # Excluded by default: student_government_id.reveal, student_privacy.approve
        "student.view",
        "student.manage",
        "student_sensitive.view",
        "student_sensitive.manage",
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
        "student_consent.configure",
        "student_privacy.view",
        "student_privacy.submit",
        "student_privacy.review",
        "student_retention.view",
        "student_retention.manage",
        "student_retention.approve",
        "student_report.view",
        "student_report.export",
        "student_government_id.view",
        "student_government_id.manage",
        "student_regulatory.manage",
        "student_exchange.use",
    }
)

DEFAULT_ROLE_TEMPLATES: tuple[RoleTemplateSpec, ...] = (
    RoleTemplateSpec(
        template_code="SCHOOL_PRINCIPAL",
        display_name="School Principal",
        description=(
            "Comprehensive ordinary School and Student operational authority plus School-local "
            "role and staff administration. Excludes Trust-only governance, approval policy "
            "administration, unmasked government ID reveal, and consequential privacy approvals."
        ),
        scope_type="SCHOOL",
        version=1,
        permissions=DEFAULT_PRINCIPAL_PERMISSIONS,
    ),
    RoleTemplateSpec(
        template_code="SCHOOL_OPERATIONAL_ADMIN",
        display_name="School Operational Administrator",
        description=(
            "Day-to-day School profile, campus, facilities, committee, document, branding, "
            "numbering, and regulatory administration without role or sensitive student access."
        ),
        scope_type="SCHOOL",
        version=1,
        permissions=frozenset(
            {
                "organization.view",
                "school.view",
                "school.manage",
                "campus.view",
                "campus.manage",
                "campus_assignment.manage",
                "school_regulatory.view",
                "school_regulatory.manage",
                "committee.view",
                "committee.manage",
                "document.view",
                "document.manage",
                "document.download",
                "branding.view",
                "branding.manage",
                "numbering.view",
                "numbering.manage",
                "policy.view",
                "academic.view",
                "audit.view",
            }
        ),
    ),
    RoleTemplateSpec(
        template_code="SCHOOL_ACCESS_ADMIN",
        display_name="School Access Administrator",
        description=(
            "Explicitly authorized School-local role, assignment, and staff access administration "
            "within one School. Confers no Trust-wide or operational student data access."
        ),
        scope_type="SCHOOL",
        version=1,
        permissions=frozenset(
            {
                "organization.view",
                "school.view",
                "role.view",
                "role.manage",
                "role.assign",
                "membership.view",
                "membership.invite_school",
                "membership.remove_school",
                "audit.view",
            }
        ),
    ),
    RoleTemplateSpec(
        template_code="ACADEMIC_COORDINATOR",
        display_name="Academic Coordinator",
        description=(
            "Academic structure, curriculum, calendars, progression rules, subject assignments, "
            "rosters, and capacity visibility without capacity approval or administrative access."
        ),
        scope_type="SCHOOL",
        version=1,
        permissions=frozenset(
            {
                "school.view",
                "campus.view",
                "academic.view",
                "academic.manage",
                "academic_calendar.manage",
                "academic_progression.manage",
                "student.view",
                "student_academic.search",
                "student_enrollment.view",
                "student_enrollment.history",
                "student_roster.view",
                "student_subject.view",
                "student_subject.manage",
                "student_capacity.view",
                "student_report.view",
            }
        ),
    ),
    RoleTemplateSpec(
        template_code="STUDENT_REGISTRATION_OFFICER",
        display_name="Student Registration Officer",
        description=(
            "Student intake, guardian relationships, document uploads, duplicate review, "
            "identifier allocation, enrollment, placement, and import preparation."
        ),
        scope_type="SCHOOL",
        version=1,
        permissions=frozenset(
            {
                "school.view",
                "academic.view",
                "numbering.view",
                "student.view",
                "student.manage",
                "student_relationship.view",
                "student_relationship.manage",
                "student_relationship.verify",
                "student_document.view",
                "student_document.manage",
                "student_document.download",
                "student_duplicate.review",
                "student_identifier.view",
                "student_identifier.allocate",
                "student_enrollment.view",
                "student_enrollment.manage",
                "student_placement.manage",
                "student_eligibility.evaluate",
                "student_capacity.view",
                "student_import.view",
                "student_import.upload",
                "student_academic.search",
                "student_roster.view",
            }
        ),
    ),
    RoleTemplateSpec(
        template_code="STUDENT_RECORDS_ADMIN",
        display_name="Student Records Administrator",
        description=(
            "General Register maintenance, certificates, transfers, withdrawals, readmissions, "
            "student lifecycle history, and reporting within one School."
        ),
        scope_type="SCHOOL",
        version=1,
        permissions=frozenset(
            {
                "school.view",
                "academic.view",
                "numbering.view",
                "student.view",
                "student_identifier.view",
                "student_register.manage",
                "student_enrollment.view",
                "student_enrollment.history",
                "student_roster.view",
                "student_academic.search",
                "student_transfer.view",
                "student_transfer.request",
                "student_withdrawal.manage",
                "student_certificate.view",
                "student_certificate.issue",
                "student_readmission.manage",
                "student_lifecycle.view",
                "student_history.view",
                "student_document.view",
                "student_document.download",
                "student_report.view",
            }
        ),
    ),
    RoleTemplateSpec(
        template_code="SCHOOL_PRIVACY_OFFICER",
        display_name="School Privacy Officer",
        description=(
            "Student consent configuration, privacy-request intake/review/approval, and retention "
            "policy governance within one School (independent approval rules still apply)."
        ),
        scope_type="SCHOOL",
        version=1,
        permissions=frozenset(
            {
                "school.view",
                "audit.view",
                "student.view",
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
        ),
    ),
    RoleTemplateSpec(
        template_code="TRUST_COMPLIANCE_GOVERNANCE",
        display_name="Trust Compliance & Governance Officer",
        description=(
            "Trust-level legal entity profile, governing body register, Trust document register, "
            "data-rights requests, and read-only view of Trust branding, templates, and Schools."
        ),
        scope_type="TENANT",
        version=1,
        permissions=frozenset(
            {
                "organization.view",
                "school.view",
                "campus.view",
                "trust_legal.view",
                "trust_legal.manage",
                "trust_legal.verify",
                "trust_governance.view",
                "trust_governance.manage",
                "trust_document.view",
                "trust_document.manage",
                "trust_document.download",
                "trust_template.view",
                "trust_branding.view",
                "privacy_request.view",
                "privacy_request.manage",
                "audit.view",
            }
        ),
    ),
)

TEMPLATES_BY_CODE: dict[str, RoleTemplateSpec] = {t.template_code: t for t in DEFAULT_ROLE_TEMPLATES}


def _validate_templates() -> None:
    for tmpl in DEFAULT_ROLE_TEMPLATES:
        if not tmpl.permissions:
            raise ValueError(f"Template {tmpl.template_code!r} must have at least one permission.")
        unknown = tmpl.permissions - set(CATALOGUE)
        if unknown:
            raise ValueError(f"Template {tmpl.template_code!r} has unknown permissions: {sorted(unknown)}")
        if tmpl.scope_type == "SCHOOL":
            non_school = {p for p in tmpl.permissions if not CATALOGUE[p][1]}
            if non_school:
                raise ValueError(
                    f"SCHOOL template {tmpl.template_code!r} has Trust-only permissions: {sorted(non_school)}"
                )


_validate_templates()
