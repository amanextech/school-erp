"""Services for SCH-033: School Setup Readiness & Onboarding Checklist (derived, permission-aware)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.academics.extended_models import (
    AcademicSubject,
    CurriculumOffering,
    SchoolShift,
    SchoolWorkingPattern,
    TeachingMedium,
)
from app.academics.extended_service import _enforce_school_ctx, _require_school, applies_at_campus
from app.academics.models import (
    ACTIVE,
    AcademicClass,
    AcademicProgressionRule,
    AcademicSection,
    AcademicTerm,
    AcademicYear,
    SchoolAcademicConfig,
)
from app.academics.planning_models import (
    AcademicCampusAssociation,
    AcademicCapacityPlan,
    AcademicFacilityAssociation,
)
from app.authz.access import not_suspended, resolve
from app.authz.clock import assignment_in_force, current_marks
from app.authz.context import AuthContext
from app.authz.models import OrganizationMembership, RoleAssignment, UserAccount
from app.branding.models import InstitutionalBrandingProfile
from app.documents.models import InstitutionalDocument
from app.facilities.models import CampusFacility
from app.governance.models import InstitutionalBody, SchoolAffiliation, SchoolRegulatoryProfile
from app.numbering.models import NumberingScheme
from app.organizations.models import ACTIVE as ORG_ACTIVE, Campus, Organization, SchoolCampusAssignment
from app.organizations.timezones import local_date_for_timezone
from app.policies.models import PolicyVersion, SchoolSetting


def _held_by_working_member():
    """A role counts as current evidence only while its member can actually use it (F-35)."""
    return (
        select(OrganizationMembership.id)
        .join(UserAccount, UserAccount.id == OrganizationMembership.user_id)
        .where(
            OrganizationMembership.organization_id == RoleAssignment.organization_id,
            OrganizationMembership.id == RoleAssignment.membership_id,
            OrganizationMembership.membership_status == ORG_ACTIVE,
            UserAccount.account_status == ORG_ACTIVE,
            not_suspended(UserAccount.id),
        )
        .exists()
    )


def evaluate_school_readiness(
    session: Session,
    ctx: AuthContext,
    organization_id: int,
    school_id: int,
    *,
    category: str | None = None,
) -> dict[str, Any]:
    """Derive permission-aware School readiness from authoritative records without mutations."""
    _enforce_school_ctx(ctx, school_id)
    access = resolve(session, ctx)
    access.require("school.view", school_id)
    school = _require_school(session, organization_id, school_id, require_active=False)
    org = session.get(Organization, organization_id)
    today = local_date_for_timezone(school.timezone or (org.timezone if org is not None else "Asia/Kolkata"))

    rules: list[dict[str, Any]] = []

    def _add(
        rule_id: str,
        cat: str,
        description: str,
        applicability: str,
        perm: str,
        capability_id: str,
        evaluator,
    ) -> None:
        if category is not None and cat.upper() != category.strip().upper():
            return
        if not access.allows(perm, school_id):
            rules.append(
                {
                    "rule_id": rule_id,
                    "category": cat,
                    "description": description,
                    "applicability": applicability,
                    "status": "RESTRICTED",
                    "evidence_summary": "Insufficient permission to inspect this capability.",
                    "missing_requirement": None,
                    "recommended_action": None,
                    "capability_id": capability_id,
                }
            )
            return
        status_val, evidence, missing, action = evaluator()
        rules.append(
            {
                "rule_id": rule_id,
                "category": cat,
                "description": description,
                "applicability": applicability,
                "status": status_val,
                "evidence_summary": evidence,
                "missing_requirement": missing,
                "recommended_action": action,
                "capability_id": capability_id,
            }
        )

    # 1. School Identity & Status
    def _eval_identity():
        if school.status == ORG_ACTIVE:
            tz = school.timezone or (org.timezone if org else "Asia/Kolkata")
            return ("COMPLETE", f"School is ACTIVE (timezone: {tz}).", None, None)
        return ("INCOMPLETE", f"School status is {school.status}.", "Active School status.", "Activate School profile.")

    _add("RDY-01", "IDENTITY", "School operational status and timezone", "MANDATORY", "school.view", "school.profile", _eval_identity)

    # 2. Governing Principal
    def _eval_principal():
        cnt = session.scalar(
            select(func.count(RoleAssignment.id)).where(
                _held_by_working_member(),
                RoleAssignment.organization_id == organization_id,
                RoleAssignment.school_id == school_id,
                RoleAssignment.is_governing_principal.is_(True),
                RoleAssignment.status == ACTIVE,
                *assignment_in_force(current_marks(session)),
            )
        ) or 0
        if cnt > 0:
            return ("COMPLETE", f"{cnt} active governing Principal assignment(s).", None, None)
        return ("NOT_STARTED", "No governing Principal assigned.", "Governing Principal appointment.", "Appoint a governing Principal.")

    _add("RDY-02", "GOVERNANCE", "Governing Principal appointment", "RECOMMENDED", "role.view", "school.governing_principal", _eval_principal)

    # 3. Campus Assignment
    active_campus_ids = list(
        session.scalars(
            select(SchoolCampusAssignment.campus_id)
            .join(
                Campus,
                (Campus.organization_id == SchoolCampusAssignment.organization_id)
                & (Campus.id == SchoolCampusAssignment.campus_id),
            )
            .where(
                SchoolCampusAssignment.organization_id == organization_id,
                SchoolCampusAssignment.school_id == school_id,
                SchoolCampusAssignment.status == ORG_ACTIVE,
                Campus.status == ORG_ACTIVE,
                SchoolCampusAssignment.starts_on <= today,
                (SchoolCampusAssignment.ends_on.is_(None)) | (SchoolCampusAssignment.ends_on > today),
            )
        ).all()
    )

    def _eval_campus():
        if active_campus_ids:
            return ("COMPLETE", f"{len(active_campus_ids)} active Campus assignment(s).", None, None)
        return ("NOT_STARTED", "No active Campus assignment.", "Active School-Campus assignment.", "Assign a Campus to this School.")

    _add("RDY-03", "CAMPUS", "Active School-Campus assignment", "MANDATORY", "campus.view", "school.campuses", _eval_campus)

    # 4. Academic Configuration & Hierarchy
    active_cfg = session.scalar(
        select(SchoolAcademicConfig).where(
            SchoolAcademicConfig.organization_id == organization_id,
            SchoolAcademicConfig.school_id == school_id,
            SchoolAcademicConfig.status == ACTIVE,
            (SchoolAcademicConfig.effective_from.is_(None)) | (SchoolAcademicConfig.effective_from <= today),
            # Configuration periods are half-open: effective_to is exclusive (F-35).
            (SchoolAcademicConfig.effective_to.is_(None)) | (SchoolAcademicConfig.effective_to > today),
        )
    )

    def _eval_acad_cfg():
        if active_cfg is None:
            hist_cfg = session.scalar(
                select(SchoolAcademicConfig.id).where(
                    SchoolAcademicConfig.organization_id == organization_id,
                    SchoolAcademicConfig.school_id == school_id,
                    SchoolAcademicConfig.status == ACTIVE,
                )
            )
            if hist_cfg is not None:
                return ("INCOMPLETE", "Only historical academic configuration exists for prior dates.", "Currently applicable active academic configuration.", "Activate an academic configuration covering the current period.")
            return ("NOT_STARTED", "No ACTIVE academic configuration.", "Active academic configuration.", "Create and activate an academic configuration.")
        cls_cnt = session.scalar(select(func.count(AcademicClass.id)).where(AcademicClass.config_id == active_cfg.id)) or 0
        sec_cnt = session.scalar(select(func.count(AcademicSection.id)).where(AcademicSection.config_id == active_cfg.id)) or 0
        if cls_cnt > 0 and sec_cnt > 0:
            return ("COMPLETE", f"Active config '{active_cfg.config_code}' has {cls_cnt} class(es), {sec_cnt} section(s).", None, None)
        return ("INCOMPLETE", f"Active config '{active_cfg.config_code}' lacks classes or sections.", "Academic classes and sections.", "Add classes and sections to the active configuration.")

    _add("RDY-04", "ACADEMICS", "Active academic configuration and hierarchy", "MANDATORY", "academic.view", "academics.configs", _eval_acad_cfg)

    # 5. Academic Year & Terms
    def _eval_year():
        yr = session.scalar(
            select(AcademicYear).where(
                AcademicYear.organization_id == organization_id,
                AcademicYear.school_id == school_id,
                AcademicYear.status == ACTIVE,
                AcademicYear.starts_on <= today,
                AcademicYear.ends_on >= today,
            )
        )
        if yr is None:
            hist_yr = session.scalar(
                select(AcademicYear.id).where(
                    AcademicYear.organization_id == organization_id,
                    AcademicYear.school_id == school_id,
                    AcademicYear.status == ACTIVE,
                )
            )
            if hist_yr is not None:
                return ("INCOMPLETE", "No currently applicable ACTIVE academic year (existing active year is outside current dates).", "Currently applicable active academic year.", "Create and activate an academic year covering the current date.")
            return ("NOT_STARTED", "No ACTIVE academic year.", "Active academic year.", "Create and activate an academic year.")
        term_cnt = session.scalar(
            select(func.count(AcademicTerm.id)).where(
                AcademicTerm.academic_year_id == yr.id,
                AcademicTerm.status == ACTIVE,
            )
        ) or 0
        if term_cnt > 0:
            return ("COMPLETE", f"Active year '{yr.year_code}' has {term_cnt} active term(s).", None, None)
        return ("INCOMPLETE", f"Active year '{yr.year_code}' has no active terms.", "At least one academic term.", "Add terms to the active academic year.")

    _add("RDY-05", "ACADEMICS", "Active academic year and terms", "MANDATORY", "academic.view", "academics.years", _eval_year)

    # 6. Teaching Mediums
    def _eval_mediums():
        cnt = session.scalar(
            select(func.count(TeachingMedium.id)).where(
                TeachingMedium.organization_id == organization_id,
                TeachingMedium.school_id == school_id,
                TeachingMedium.status == ACTIVE,
            )
        ) or 0
        if cnt > 0:
            return ("COMPLETE", f"{cnt} active teaching medium(s).", None, None)
        return ("NOT_STARTED", "No teaching mediums configured.", "Active teaching medium.", "Configure at least one teaching medium.")

    _add("RDY-06", "ACADEMICS", "Teaching medium configuration", "RECOMMENDED", "academic.view", "academics.mediums", _eval_mediums)

    # 7. Subject Master & Curriculum
    def _eval_subjects():
        subj_cnt = session.scalar(
            select(func.count(AcademicSubject.id)).where(
                AcademicSubject.organization_id == organization_id,
                AcademicSubject.school_id == school_id,
                AcademicSubject.status == ACTIVE,
            )
        ) or 0
        off_cnt = (
            session.scalar(
                select(func.count(CurriculumOffering.id)).where(
                    CurriculumOffering.config_id == active_cfg.id,
                    CurriculumOffering.status == ACTIVE,
                )
            )
            or 0
            if active_cfg
            else 0
        )
        if subj_cnt > 0 and off_cnt > 0:
            return ("COMPLETE", f"{subj_cnt} subject(s), {off_cnt} active offering(s).", None, None)
        if subj_cnt > 0:
            return ("INCOMPLETE", f"{subj_cnt} subject(s) defined, 0 active offerings.", "Curriculum offerings.", "Map subjects into curriculum offerings.")
        return ("NOT_STARTED", "No subjects configured.", "Academic subjects and offerings.", "Create subjects and curriculum offerings.")

    _add("RDY-07", "ACADEMICS", "Subjects and curriculum offerings", "RECOMMENDED", "academic.view", "academics.curriculum", _eval_subjects)

    # 8. Working Patterns & Shifts
    def _eval_patterns():
        patterns = session.scalars(
            select(SchoolWorkingPattern).where(
                SchoolWorkingPattern.organization_id == organization_id,
                SchoolWorkingPattern.school_id == school_id,
                SchoolWorkingPattern.status == ACTIVE,
                SchoolWorkingPattern.effective_from <= today,
                (SchoolWorkingPattern.effective_to.is_(None)) | (SchoolWorkingPattern.effective_to > today),
            )
        ).all()
        # A Campus pattern left over from an earlier assignment configures nothing today (L-6).
        assignments = list(
            session.scalars(
                select(SchoolCampusAssignment).where(
                    SchoolCampusAssignment.organization_id == organization_id,
                    SchoolCampusAssignment.school_id == school_id,
                )
            ).all()
        )
        pat_cnt = sum(1 for p in patterns if applies_at_campus(p, assignments, today))
        shifts = session.scalars(
            select(SchoolShift).where(
                SchoolShift.organization_id == organization_id,
                SchoolShift.school_id == school_id,
                SchoolShift.status == ACTIVE,
                SchoolShift.effective_from <= today,
                (SchoolShift.effective_to.is_(None)) | (SchoolShift.effective_to > today),
            )
        ).all()
        sh_cnt = sum(1 for s in shifts if applies_at_campus(s, assignments, today))
        if pat_cnt > 0 or sh_cnt > 0:
            return ("COMPLETE", f"{pat_cnt} active pattern(s), {sh_cnt} active shift(s).", None, None)
        return ("NOT_STARTED", "Using School default working-day settings.", "Working pattern or shift configuration.", "Configure working patterns or shifts if needed.")

    _add("RDY-08", "OPERATIONS", "Working patterns and shifts", "RECOMMENDED", "academic.view", "academics.working_patterns", _eval_patterns)

    # 9. Campus Facilities
    def _eval_facilities():
        if not active_campus_ids:
            return ("NOT_APPLICABLE", "No active Campus assigned.", None, None)
        cnt = session.scalar(
            select(func.count(CampusFacility.id)).where(
                CampusFacility.organization_id == organization_id,
                CampusFacility.campus_id.in_(active_campus_ids),
                CampusFacility.status == ACTIVE,
            )
        ) or 0
        if cnt > 0:
            return ("COMPLETE", f"{cnt} active physical facility record(s).", None, None)
        return ("NOT_STARTED", "No physical facilities recorded.", "Physical rooms/facilities.", "Add buildings and facilities if required.")

    _add("RDY-09", "FACILITIES", "Campus physical facilities", "OPTIONAL", "campus.view", "campus.facilities", _eval_facilities)

    # 10. Academic Associations
    def _eval_assocs():
        if active_cfg is None:
            return ("NOT_APPLICABLE", "No active academic configuration.", None, None)
        ca = session.scalar(select(func.count(AcademicCampusAssociation.id)).where(AcademicCampusAssociation.config_id == active_cfg.id, AcademicCampusAssociation.status == ACTIVE)) or 0
        fa = session.scalar(select(func.count(AcademicFacilityAssociation.id)).where(AcademicFacilityAssociation.config_id == active_cfg.id, AcademicFacilityAssociation.status == ACTIVE)) or 0
        if ca > 0 or fa > 0:
            return ("COMPLETE", f"{ca} Campus association(s), {fa} facility association(s).", None, None)
        return ("NOT_STARTED", "No Campus or facility associations configured.", None, "Link academic units to Campuses/facilities if multi-campus.")

    _add("RDY-10", "FACILITIES", "Multi-campus academic and facility associations", "OPTIONAL", "academic.view", "academics.associations", _eval_assocs)

    # 11. Capacity Planning
    def _eval_capacity():
        cnt = session.scalar(
            select(func.count(AcademicCapacityPlan.id)).where(
                AcademicCapacityPlan.organization_id == organization_id,
                AcademicCapacityPlan.school_id == school_id,
                AcademicCapacityPlan.status == "APPROVED",
                # Capacity periods are inclusive; a future-effective plan is not current (F-35).
                AcademicCapacityPlan.effective_from <= today,
                (AcademicCapacityPlan.effective_to.is_(None)) | (AcademicCapacityPlan.effective_to >= today),
            )
        ) or 0
        if cnt > 0:
            return ("COMPLETE", f"{cnt} currently effective APPROVED capacity plan(s).", None, None)
        future = session.scalar(
            select(func.count(AcademicCapacityPlan.id)).where(
                AcademicCapacityPlan.organization_id == organization_id,
                AcademicCapacityPlan.school_id == school_id,
                AcademicCapacityPlan.status == "APPROVED",
                AcademicCapacityPlan.effective_from > today,
            )
        ) or 0
        if future > 0:
            return ("INCOMPLETE", f"{future} APPROVED capacity plan(s) take effect in the future; none is current.", "Currently effective approved capacity plan.", "Approve a capacity plan covering the current date.")
        return ("NOT_STARTED", "No APPROVED capacity plans.", "Approved academic capacity plan.", "Create and approve annual capacity plans.")

    _add("RDY-11", "CAPACITY", "Approved academic capacity plans", "RECOMMENDED", "academic.view", "academics.capacity", _eval_capacity)

    # 12. Progression Rules
    def _eval_progression():
        cnt = session.scalar(
            select(func.count(AcademicProgressionRule.id)).where(
                AcademicProgressionRule.organization_id == organization_id,
                AcademicProgressionRule.school_id == school_id,
                AcademicProgressionRule.status == ACTIVE,
                AcademicProgressionRule.config_id == (active_cfg.id if active_cfg is not None else -1),
                AcademicProgressionRule.effective_from <= today,
                (AcademicProgressionRule.effective_to.is_(None)) | (AcademicProgressionRule.effective_to > today),
            )
        ) or 0
        if cnt > 0:
            return ("COMPLETE", f"{cnt} currently applicable progression rule(s).", None, None)
        return ("NOT_STARTED", "No progression rules configured.", None, "Configure class progression rules.")

    _add("RDY-12", "ACADEMICS", "Academic progression rules", "OPTIONAL", "academic.view", "academics.progression", _eval_progression)

    # 13. Policies & Settings
    def _eval_policies():
        s_cnt = session.scalar(
            select(func.count(SchoolSetting.id)).where(
                SchoolSetting.organization_id == organization_id,
                SchoolSetting.school_id == school_id,
                SchoolSetting.status == ACTIVE,
                SchoolSetting.effective_from <= today,
                (SchoolSetting.effective_to.is_(None)) | (SchoolSetting.effective_to > today),
            )
        ) or 0
        p_cnt = session.scalar(
            select(func.count(PolicyVersion.id)).where(
                PolicyVersion.organization_id == organization_id,
                PolicyVersion.school_id == school_id,
                PolicyVersion.status == ACTIVE,
                PolicyVersion.effective_from <= today,
                (PolicyVersion.effective_to.is_(None)) | (PolicyVersion.effective_to > today),
            )
        ) or 0
        if s_cnt > 0 or p_cnt > 0:
            return ("COMPLETE", f"{s_cnt} setting(s), {p_cnt} policy version(s).", None, None)
        return ("NOT_STARTED", "No custom School settings or policies.", None, "Review School settings and policies.")

    _add("RDY-13", "POLICIES", "School operational settings and policies", "RECOMMENDED", "policy.view", "school.policies", _eval_policies)

    # 14. Regulatory & Affiliations
    def _eval_reg():
        prof = session.scalar(select(SchoolRegulatoryProfile.id).where(SchoolRegulatoryProfile.organization_id == organization_id, SchoolRegulatoryProfile.school_id == school_id))
        successor = aliased(SchoolAffiliation)
        not_succeeded = ~(
            select(successor.id)
            .where(
                successor.organization_id == SchoolAffiliation.organization_id,
                successor.id == SchoolAffiliation.superseded_by_id,
                successor.status == ACTIVE,
                successor.effective_from <= today,
            )
            .exists()
        )
        aff = session.scalar(
            select(func.count(SchoolAffiliation.id)).where(
                not_succeeded,
                SchoolAffiliation.organization_id == organization_id,
                SchoolAffiliation.school_id == school_id,
                SchoolAffiliation.status == ACTIVE,
                SchoolAffiliation.effective_from <= today,
                (SchoolAffiliation.valid_until.is_(None)) | (SchoolAffiliation.valid_until >= today),
            )
        ) or 0
        lapsed = session.scalar(
            select(func.count(SchoolAffiliation.id)).where(
                not_succeeded,
                SchoolAffiliation.organization_id == organization_id,
                SchoolAffiliation.school_id == school_id,
                SchoolAffiliation.status.in_((ACTIVE, "EXPIRED")),
                SchoolAffiliation.valid_until < today,
            )
        ) or 0
        if prof is not None and aff > 0:
            return ("COMPLETE", f"Regulatory profile present, {aff} currently valid affiliation(s).", None, None)
        if prof is None and aff == 0 and lapsed == 0:
            return ("NOT_STARTED", "No statutory profile or affiliations recorded.", None, "Add statutory profile and board affiliations.")
        # Partial evidence is never reported as complete (F-35).
        missing = []
        if prof is None:
            missing.append("statutory profile")
        if aff == 0:
            missing.append("currently valid affiliation" + (f" ({lapsed} expired)" if lapsed else ""))
        return (
            "INCOMPLETE",
            f"Regulatory profile={'present' if prof else 'absent'}, {aff} currently valid affiliation(s), {lapsed} expired.",
            "; ".join(missing),
            "Complete the statutory profile and record a currently valid affiliation or recognition.",
        )

    _add("RDY-14", "GOVERNANCE", "Statutory profile and board affiliations", "UNDETERMINED", "school_regulatory.view", "school.regulatory", _eval_reg)

    # 15. Committees
    def _eval_committees():
        cnt = session.scalar(select(func.count(InstitutionalBody.id)).where(InstitutionalBody.organization_id == organization_id, InstitutionalBody.school_id == school_id, InstitutionalBody.status == ACTIVE)) or 0
        if cnt > 0:
            return ("COMPLETE", f"{cnt} active committee(s).", None, None)
        return ("NOT_STARTED", "No School committees configured.", None, "Add School management committees if applicable.")

    _add("RDY-15", "GOVERNANCE", "School management committees", "OPTIONAL", "committee.view", "school.committees", _eval_committees)

    # 16. Compliance Documents
    def _eval_docs():
        valid_cnt = session.scalar(
            select(func.count(InstitutionalDocument.id)).where(
                InstitutionalDocument.organization_id == organization_id,
                InstitutionalDocument.school_id == school_id,
                InstitutionalDocument.status == ACTIVE,
                (InstitutionalDocument.effective_from.is_(None)) | (InstitutionalDocument.effective_from <= today),
                (InstitutionalDocument.expiry_date.is_(None)) | (InstitutionalDocument.expiry_date >= today),
            )
        ) or 0
        if valid_cnt > 0:
            return ("COMPLETE", f"{valid_cnt} valid non-expired compliance document(s).", None, None)
        expired_cnt = session.scalar(
            select(func.count(InstitutionalDocument.id)).where(
                InstitutionalDocument.organization_id == organization_id,
                InstitutionalDocument.school_id == school_id,
                InstitutionalDocument.status == ACTIVE,
                InstitutionalDocument.expiry_date < today,
            )
        ) or 0
        if expired_cnt > 0:
            return ("INCOMPLETE", f"{expired_cnt} expired compliance document(s), 0 valid.", "Valid non-expired compliance document.", "Renew or upload valid compliance documents.")
        return ("NOT_STARTED", "No compliance documents uploaded.", None, "Upload compliance documents if applicable.")

    _add("RDY-16", "COMPLIANCE", "Compliance documents", "UNDETERMINED", "document.view", "school.documents", _eval_docs)

    # 17. Branding
    def _eval_branding():
        b_cnt = session.scalar(select(func.count(InstitutionalBrandingProfile.id)).where(InstitutionalBrandingProfile.organization_id == organization_id, InstitutionalBrandingProfile.school_id == school_id, InstitutionalBrandingProfile.status == ACTIVE, InstitutionalBrandingProfile.effective_from <= today, (InstitutionalBrandingProfile.effective_to.is_(None)) | (InstitutionalBrandingProfile.effective_to > today))) or 0
        if b_cnt > 0:
            return ("COMPLETE", f"{b_cnt} currently applicable branding profile(s).", None, None)
        return ("NOT_STARTED", "No active branding profile.", "Branding profile.", "Configure and activate a branding profile.")

    _add("RDY-17", "OPERATIONS", "School branding profile", "RECOMMENDED", "branding.view", "school.branding", _eval_branding)

    # 18. Numbering
    def _eval_numbering():
        n_cnt = session.scalar(select(func.count(NumberingScheme.id)).where(NumberingScheme.organization_id == organization_id, NumberingScheme.school_id == school_id, NumberingScheme.status == ACTIVE)) or 0
        if n_cnt > 0:
            return ("COMPLETE", f"{n_cnt} active numbering scheme(s).", None, None)
        return ("NOT_STARTED", "No active numbering scheme.", "Reference-number schemes.", "Configure reference-number schemes.")

    _add("RDY-18", "OPERATIONS", "School reference-number schemes", "RECOMMENDED", "numbering.view", "school.numbering", _eval_numbering)

    # 19. Staff and access setup
    def _eval_staff():
        members = session.scalar(
            select(func.count(func.distinct(RoleAssignment.membership_id))).where(
                _held_by_working_member(),
                RoleAssignment.organization_id == organization_id,
                RoleAssignment.status == ACTIVE,
                *assignment_in_force(current_marks(session)),
                RoleAssignment.scope_type == "SCHOOL",
                RoleAssignment.school_id == school_id,
            )
        ) or 0
        if members > 1:
            return ("COMPLETE", f"{members} member(s) hold current School-level roles.", None, None)
        if members == 1:
            return ("INCOMPLETE", "Only one member holds a current School-level role.", "Additional School staff access.", "Invite School staff and assign roles.")
        return ("NOT_STARTED", "No member holds a current School-level role.", "School staff access.", "Invite School staff and assign roles.")

    _add("RDY-19", "ACCESS", "School staff and access setup", "RECOMMENDED", "role.view", "school.access", _eval_staff)

    mandatory_rules = [r for r in rules if r["applicability"] == "MANDATORY"]
    recommended_rules = [r for r in rules if r["applicability"] == "RECOMMENDED"]
    optional_rules = [r for r in rules if r["applicability"] == "OPTIONAL"]
    # Applicability depends on jurisdiction and board, which the Foundation does not know:
    # these are reported for review, never as mandatory gates (F-35, P-12).
    undetermined_rules = [r for r in rules if r["applicability"] == "UNDETERMINED"]

    return {
        "organization_id": organization_id,
        "school_id": school_id,
        "summary": {
            "mandatory_total": len(mandatory_rules),
            "mandatory_complete": sum(1 for r in mandatory_rules if r["status"] == "COMPLETE"),
            "recommended_total": len(recommended_rules),
            "recommended_complete": sum(1 for r in recommended_rules if r["status"] == "COMPLETE"),
            "optional_total": len(optional_rules),
            "optional_complete": sum(1 for r in optional_rules if r["status"] == "COMPLETE"),
            "undetermined_total": len(undetermined_rules),
            "undetermined_complete": sum(1 for r in undetermined_rules if r["status"] == "COMPLETE"),
            "restricted_count": sum(1 for r in rules if r["status"] == "RESTRICTED"),
            "overall_mandatory_ready": bool(mandatory_rules) and all(r["status"] == "COMPLETE" for r in mandatory_rules),
        },
        "rules": rules,
        "future_modules": {
            "ADMISSIONS": {"status": "NOT_APPLICABLE", "note": "Future module; no gating enforced in Foundation."},
            "STUDENT_MANAGEMENT": {"status": "NOT_APPLICABLE", "note": "Future module; no gating enforced in Foundation."},
            "STUDENT_FEES": {"status": "NOT_APPLICABLE", "note": "Future module; no gating enforced in Foundation."},
        },
    }
