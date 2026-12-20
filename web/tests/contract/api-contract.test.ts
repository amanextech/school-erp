/**
 * Every client call must match the backend's OpenAPI document. `openapi.json` is a
 * snapshot of `app.openapi()`; regenerate it from backend/ when the API changes:
 *   uv run --frozen python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=1, sort_keys=True))" > ../web/tests/contract/openapi.json
 */
import { describe, expect, it } from "vitest";

import * as academics from "@/lib/api/academics";
import * as curriculum from "@/lib/api/curriculum";
import * as auth from "@/lib/api/auth";
import * as legal from "@/lib/api/legal";
import * as gov from "@/lib/api/governance-register";
import * as docs from "@/lib/api/trust-documents";
import * as schoolDocs from "@/lib/api/school-documents";
import * as regulatory from "@/lib/api/school-regulatory";
import * as requirements from "@/lib/api/compliance-requirements";
import * as tpl from "@/lib/api/trust-templates";
import * as brand from "@/lib/api/trust-branding";
import * as campuses from "@/lib/api/campuses";
import * as reg from "@/lib/api/student-registers";
import * as stu from "@/lib/api/students";
import * as assignments from "@/lib/api/campus-assignments";
import * as legalEntity from "@/lib/api/legal-entity";
import * as api from "@/lib/api/organizations";
import * as platform from "@/lib/api/platform";
import * as workspaces from "@/lib/api/workspaces";
import { updateOwnName } from "@/lib/api/platform";
import { forgetLoginCsrf } from "@/lib/api/client";
import { formatDate, parseInstant } from "@/lib/format";

import { mockApi } from "../support/harness";
import spec from "./openapi.json";
import baseline from "./uncovered-operations.json";

type Schema = { properties?: Record<string, unknown>; required?: string[] };
type Operation = {
  requestBody?: { content: Record<string, { schema: { $ref: string } }> };
  parameters?: { name: string; in: string }[];
};

const paths = spec.paths as unknown as Record<string, Record<string, Operation>>;
const schemas = spec.components.schemas as unknown as Record<string, Schema>;

const email = "a@example.test";
const version = { expected_row_version: 1, reason: "r" };
const scope = { scope_type: "TENANT" as const, school_id: null };

const requirementBody = { name: "N", category: "FIRE_SAFETY", designation: "MANDATORY", verification_required: true, effective_from: "2026-04-01", change_reason: "R" };

const CALLS: [string, () => Promise<unknown>][] = [
  // STU-FE-001: Student identity, search, details, documents, duplicates, guardians and emergency contacts.
  ["createStudent", () => stu.createStudent(1, 2, { full_name: "Asha Rao", date_of_birth: "2015-06-01", duplicate_acknowledgement_reason: "Different child" })],
  ["checkDuplicates", () => stu.checkDuplicates(1, 2, { full_name: "Asha Rao", date_of_birth: null })],
  ["searchStudents", () => stu.searchStudents(1, 2, { q: "Asha", admission_no: "A1", gr_no: "G1", record_status: "ACTIVE", academic_year_id: 3, class_id: 4, section_id: 5, stream_id: 6, campus_id: 7, sort: "name" }, 25, 0)],
  ["getStudent", () => stu.getStudent(1, 2, 8)],
  ["updatePersonalDetails", () => stu.updatePersonalDetails(1, 2, 8, { expected_row_version: 1, gender: "F", contact_phone: "9", contact_email: "a@example.test", address: { city: "Pune" } })],
  ["getSensitiveDetails", () => stu.getSensitiveDetails(1, 2, 8)],
  ["updateSensitiveDetails", () => stu.updateSensitiveDetails(1, 2, 8, { expected_row_version: 1, blood_group: "O+", special_needs_note: null })],
  ["listIdentityVersions", () => stu.listIdentityVersions(1, 2, 8)],
  ["correctIdentity", () => stu.correctIdentity(1, 2, 8, { expected_version_number: 1, reason: "Typo", full_name: "Asha Rao", given_name: null, family_name: null, preferred_name: null, date_of_birth: null })],
  ["scanForDuplicates", () => stu.scanForDuplicates(1, 2, 8)],
  ["listDuplicateCases", () => stu.listDuplicateCases(1, 2, "OPEN", 25, 0)],
  ["decideDuplicateCase", () => stu.decideDuplicateCase(1, 2, 9, { expected_row_version: 1, outcome: "NOT_DUPLICATE", reason: "Different people" })],
  ["listStudentDocuments", () => stu.listDocuments(1, 2, 8)],
  ["getStudentDocument", () => stu.getDocument(1, 2, 8, 4)],
  ["uploadStudentDocument", () => stu.uploadDocument(1, 2, 8, { category: "OTHER", title: "Scan", change_reason: "Initial upload", file: new File(["x"], "a.pdf", { type: "application/pdf" }) })],
  ["uploadStudentDocumentVersion", () => stu.uploadDocumentVersion(1, 2, 8, 4, { file: new File(["x"], "a.pdf", { type: "application/pdf" }), change_reason: "Rescan", expected_row_version: 1 })],
  ["downloadStudentDocument", () => stu.downloadDocument(1, 2, 8, 4, 2)],
  ["verifyStudentDocument", () => stu.verifyDocument(1, 2, 8, 4, { expected_row_version: 1, verification_status: "INTERNALLY_REVIEWED" })],
  ["retireStudentDocument", () => stu.retireDocument(1, 2, 8, 4, { expected_row_version: 1 })],
  ["getStudentRegistries", () => reg.getRegistries(1, 2)],
  ["listNumberingSchemes", () => reg.listNumberingSchemes(1, 2, "ADMISSION_NO")],
  ["createNumberingScheme", () => reg.createNumberingScheme(1, 2, { scheme_code: "ADM", reference_type: "ADMISSION_NO", prefix: "A", suffix: "", padding_width: 4, start_number: 1, format_pattern: "{PREFIX}{SEQ}", reset_policy: "NEVER", effective_from: "2026-04-01", effective_to: null })],
  ["activateNumberingScheme", () => reg.activateNumberingScheme(1, 2, 3, 1)],
  ["retireNumberingScheme", () => reg.retireNumberingScheme(1, 2, 3, 1, "2027-03-31")],
  ["previewNumberingScheme", () => reg.previewNumberingScheme(1, 2, 3, "2026-12-19")],
  ["listStudentIdentifiers", () => reg.listIdentifiers(1, 2, 8, true)],
  ["allocateStudentIdentifier", () => reg.allocateIdentifier(1, 2, 8, "GR_NO")],
  ["issueManualStudentIdentifier", () => reg.issueManualIdentifier(1, 2, 8, { registry: "ADMISSION_NO", value: "OLD-1", reason: "Old register" })],
  ["correctStudentIdentifier", () => reg.correctIdentifier(1, 2, 8, 4, { expected_row_version: 1, new_value: "OLD-2", reason: "Typo" })],
  ["listRegisterEntries", () => reg.listRegisterEntries(1, 2, 8)],
  ["establishRegisterEntry", () => reg.establishRegisterEntry(1, 2, 8)],
  ["finalizeRegisterEntry", () => reg.finalizeRegisterEntry(1, 2, 8, 4, 1)],
  ["runRegisterReport", () => reg.runRegisterReport(1, 2, { status: "ACTIVE", limit: 50, offset: 0 })],
  ["exportRegisterReport", () => reg.exportRegisterReport(1, 2, { status: "ACTIVE" })],
  ["getRegisterPolicies", () => reg.getRegisterPolicies(1, 2, true)],
  ["setRegisterPolicy", () => reg.setRegisterPolicy(1, 2, { readmission_gr_rule: "CASE_BY_CASE", basis_reference: "Trust resolution 4" })],
  ["evaluateReadmission", () => reg.evaluateReadmission(1, 2, 8)],
  ["listReadmissionDecisions", () => reg.listReadmissionDecisions(1, 2, 8)],
  ["decideReadmission", () => reg.decideReadmission(1, 2, 8, { previous_entry_id: 4, decision: "REUSE_PREVIOUS", reason: "Same child", basis_reference: "Trust resolution 4" })],
  ["listStudentImports", () => reg.listImports(1, 2, 50, 0)],
  ["uploadStudentImport", () => reg.uploadImport(1, 2, { file: new File(["full_name\nAsha"], "s.csv", { type: "text/csv" }), dateFormat: "ISO", excludedColumns: [] })],
  ["getStudentImport", () => reg.getImport(1, 2, 9)],
  ["listStudentImportRows", () => reg.listImportRows(1, 2, 9, { outcome: "VALID", limit: 100, offset: 0 })],
  ["decideStudentImportRow", () => reg.decideImportRow(1, 2, 9, 3, { decision: "SKIP", reason: "Not needed" })],
  ["executeStudentImport", () => reg.executeImport(1, 2, 9)],
  ["cancelStudentImport", () => reg.cancelImport(1, 2, 9)],
  ["createRelatedPerson", () => stu.createRelatedPerson(1, 2, { full_name: "Mira Rao", mobile_number: "9", email: null, alternate_number: null, address: null })],
  ["searchRelatedPersons", () => stu.searchRelatedPersons(1, 2, "Mira", 10, 0)],
  ["getRelatedPerson", () => stu.getRelatedPerson(1, 2, 5)],
  ["updateRelatedPerson", () => stu.updateRelatedPerson(1, 2, 5, { expected_row_version: 1, full_name: "Mira Rao", mobile_number: "9", email: null, alternate_number: null, address: null, status: "ACTIVE" })],
  ["listGuardians", () => stu.listGuardians(1, 2, 8)],
  ["addGuardian", () => stu.addGuardian(1, 2, 8, { person_id: 5, relationship_type: "MOTHER", is_primary: true, started_on: null })],
  ["updateGuardian", () => stu.updateGuardian(1, 2, 8, 6, { expected_row_version: 1, relationship_type: "FATHER", started_on: null })],
  ["verifyGuardian", () => stu.verifyGuardian(1, 2, 8, 6, { expected_row_version: 1, outcome: "VERIFIED", evidence_document_id: null })],
  ["setPrimaryGuardian", () => stu.setPrimaryGuardian(1, 2, 8, 6, { expected_row_version: 1, primary: true })],
  ["endGuardian", () => stu.endGuardian(1, 2, 8, 6, { expected_row_version: 1, ended_on: null })],
  ["listEmergencyContacts", () => stu.listEmergencyContacts(1, 2, 8)],
  ["addEmergencyContact", () => stu.addEmergencyContact(1, 2, 8, { person_id: 5, relationship_label: "Aunt", priority: 1, is_authorized_pickup: false, started_on: null })],
  ["updateEmergencyContact", () => stu.updateEmergencyContact(1, 2, 8, 7, { expected_row_version: 1, relationship_label: "Aunt", priority: 2, is_authorized_pickup: true })],
  ["endEmergencyContact", () => stu.endEmergencyContact(1, 2, 8, 7, { expected_row_version: 1, ended_on: null })],
  // SCH-010 / SCH-011: academic boards, templates, years and calendars.
  ["listBoards (academics)", () => academics.listBoards(1, 2)],
  ["listTemplateVersions (academics)", () => academics.listTemplateVersions(1, 2, 3)],
  ["listConfigs (academics)", () => academics.listConfigs(1, 2)],
  ["createConfig (academics)", () => academics.createConfig(1, 2, { config_code: "STD", name: "Standard", effective_from: "2026-04-01", effective_to: null, source_board_id: 1, source_config_id: null })],
  ["createConfigFromTemplate (academics)", () => academics.createConfigFromTemplate(1, 2, { config_code: "STD", name: "Standard", effective_from: "2026-04-01", effective_to: null, template_version_id: 7, activate: true })],
  ["activateConfig (academics)", () => academics.activateConfig(1, 2, 3, 1)],
  ["getConfig (academics)", () => academics.getConfig(1, 2, 3, "2026-04-01")],
  ["updateConfig (academics)", () => academics.updateConfig(1, 2, 3, 1, { name: "Renamed" })],
  ["archiveConfig (academics)", () => academics.archiveConfig(1, 2, 3, 1)],
  ["listDepartments (academics)", () => academics.listDepartments(1, 2)],
  ["createDepartment (academics)", () => academics.createDepartment(1, 2, { department_code: "SCI", name: "Science", description: null, display_order: 1 })],
  ["updateDepartment (academics)", () => academics.updateDepartment(1, 2, 4, 1, { status: "INACTIVE" })],
  ["createUnit levels (academics)", () => academics.createUnit(1, 2, 3, "levels", { level_code: "PRI", name: "Primary", display_order: 1 })],
  ["updateUnit levels (academics)", () => academics.updateUnit(1, 2, 3, "levels", 6, 1, { status: "INACTIVE" })],
  ["createUnit streams (academics)", () => academics.createUnit(1, 2, 3, "streams", { stream_code: "SCI", name: "Science", display_order: 1 })],
  ["updateUnit streams (academics)", () => academics.updateUnit(1, 2, 3, "streams", 6, 1, { status: "INACTIVE" })],
  ["createUnit classes (academics)", () => academics.createUnit(1, 2, 3, "classes", { class_code: "C1", name: "Class 1", display_order: 1, allows_streams: false })],
  ["updateUnit classes (academics)", () => academics.updateUnit(1, 2, 3, "classes", 6, 1, { status: "INACTIVE" })],
  ["createUnit sections (academics)", () => academics.createUnit(1, 2, 3, "sections", { class_id: 5, section_code: "A", name: "A", display_order: 1 })],
  ["updateUnit sections (academics)", () => academics.updateUnit(1, 2, 3, "sections", 6, 1, { status: "INACTIVE" })],
  ["listProgressionRules (academics)", () => academics.listProgressionRules(1, 2, 3)],
  ["createProgressionRule (academics)", () => academics.createProgressionRule(1, 2, { config_id: 3, rule_name: "Up", source_class_id: 4, source_stream_id: null, outcome_type: "PROMOTE", target_class_id: 5, target_stream_id: null, is_default: true, requires_approval: false, effective_from: "2026-04-01", effective_to: null })],
  ["activateProgressionRule (academics)", () => academics.activateProgressionRule(1, 2, 6, 1)],
  ["retireProgressionRule (academics)", () => academics.retireProgressionRule(1, 2, 6, 1)],
  ["previewProgression (academics)", () => academics.previewProgression(1, 2, { config_id: 3, source_class_id: 4, source_stream_id: 7, as_of: "2026-04-01" })],
  ["listMediums", () => curriculum.listMediums(1, 2)],
  ["createMedium", () => curriculum.createMedium(1, 2, { medium_code: "GUJ", name: "Gujarati", description: null, is_default: true })],
  ["updateMedium", () => curriculum.updateMedium(1, 2, 3, { expected_row_version: 1, status: "INACTIVE" })],
  ["listMediumAssignments", () => curriculum.listMediumAssignments(1, 2, 3)],
  ["createMediumAssignment", () => curriculum.createMediumAssignment(1, 2, 3, { medium_id: 4, target_kind: "CONFIG", class_id: null, stream_id: null, section_id: null, is_primary: true })],
  ["retireMediumAssignment", () => curriculum.retireMediumAssignment(1, 2, 3, 4, 1)],
  ["effectiveMediums", () => curriculum.effectiveMediums(1, 2, 3, { class_id: 4, stream_id: 5 })],
  ["listSubjects", () => curriculum.listSubjects(1, 2)],
  ["createSubject", () => curriculum.createSubject(1, 2, { subject_code: "MATH", name: "Mathematics", category: "CORE", description: null, department_id: null })],
  ["updateSubject", () => curriculum.updateSubject(1, 2, 3, { expected_row_version: 1, name: "Maths" })],
  ["listOfferings", () => curriculum.listOfferings(1, 2, 3)],
  ["createOffering", () => curriculum.createOffering(1, 2, 3, { subject_id: 4, level_id: null, class_id: 5, stream_id: null, section_id: null, offering_type: "MANDATORY", display_order: 1 })],
  ["updateOffering", () => curriculum.updateOffering(1, 2, 3, 4, { expected_row_version: 1, offering_type: "ELECTIVE", display_order: 2 })],
  ["retireOffering", () => curriculum.retireOffering(1, 2, 3, 4, 1)],
  ["listGroups", () => curriculum.listGroups(1, 2, 3)],
  ["createGroup", () => curriculum.createGroup(1, 2, 3, { group_code: "G", name: "G", group_kind: "ELECTIVE_GROUP", class_id: null, stream_id: null, min_select: 1, max_select: 1, display_order: 1 })],
  ["updateGroup", () => curriculum.updateGroup(1, 2, 3, 4, { expected_row_version: 1, name: "G", min_select: 0, max_select: 2, display_order: 1 })],
  ["retireGroup", () => curriculum.retireGroup(1, 2, 3, 4, 1)],
  ["addGroupItem", () => curriculum.addGroupItem(1, 2, 3, 4, 5, 1)],
  ["retireGroupItem", () => curriculum.retireGroupItem(1, 2, 3, 4, 5)],
  ["listYears (academics)", () => academics.listYears(1, 2, 20, 0)],
  ["getYear (academics)", () => academics.getYear(1, 2, 4)],
  ["createYear (academics)", () => academics.createYear(1, 2, { year_code: "2026-27", name: "2026-27", starts_on: "2026-04-01", ends_on: "2027-03-31", academic_config_id: null })],
  ["updateYear (academics)", () => academics.updateYear(1, 2, 4, 1, { name: "Renamed" })],
  ["transitionYear (academics)", () => academics.transitionYear(1, 2, 4, "ACTIVATE", 1)],
  ["listTerms (academics)", () => academics.listTerms(1, 2, 4)],
  ["createTerm (academics)", () => academics.createTerm(1, 2, 4, { term_code: "T1", name: "Term 1", display_order: 1, starts_on: "2026-04-01", ends_on: "2026-09-30" })],
  ["updateTerm (academics)", () => academics.updateTerm(1, 2, 4, 5, 1, { status: "INACTIVE" })],
  ["listEntries (academics)", () => academics.listEntries(1, 2, 4)],
  ["createEntry (academics)", () => academics.createEntry(1, 2, 4, { title: "Holiday", entry_type: "HOLIDAY", starts_on: "2026-08-15", ends_on: "2026-08-15", description: null, is_working_day: false, academic_term_id: null })],
  ["updateEntry (academics)", () => academics.updateEntry(1, 2, 4, 6, 1, { status: "CANCELLED" })],
  ["listCampuses", () => campuses.listCampuses(1, { status: "ACTIVE", limit: 20, offset: 0 })],
  ["getCampus", () => campuses.getCampus(1, 7)],
  ["createCampus", () => campuses.createCampus(1, { name: "Main Campus", campus_code: "MAIN", address: { city: "Pune" } })],
  ["updateCampus", () => campuses.updateCampus(1, 7, 2, { name: "Main Campus", status: "INACTIVE" })],
  ["listAssignments organization", () => assignments.listAssignments(1, { campus_id: 7, status: "ACTIVE", timeframe: "CURRENT", limit: 100, offset: 0 })],
  ["listAssignments school", () => assignments.listAssignments(1, { school_id: 3, status: "CANCELLED" })],
  ["assignCampus", () => assignments.assignCampus(1, 3, { campus_id: 7, starts_on: "2026-04-01", ends_on: null })],
  ["endAssignment", () => assignments.endAssignment(1, 3, 9, { ends_on: "2027-03-31", expected_row_version: 1 })],
  ["cancelAssignment", () => assignments.cancelAssignment(1, 3, 9, { expected_row_version: 1 })],
  ["createSchoolCampus", () => assignments.createSchoolCampus(1, 3, { name: "Annex", campus_code: "ANX", address: { city: "Pune" }, starts_on: "2026-04-01", ends_on: null })],
  ["getMe", () => auth.getMe()],
  ["getSession", () => auth.getSession()],
  ["listWorkspaces", () => workspaces.listWorkspaces()],
  ["selectWorkspace trust", () => workspaces.selectWorkspace({ organization_id: 1, workspace_type: "TRUST", school_id: null })],
  ["selectWorkspace school", () => workspaces.selectWorkspace({ organization_id: 1, workspace_type: "SCHOOL", school_id: 2 })],
  ["getLegalOverview", () => legalEntity.getLegalOverview(1)],
  ["getLegalOptions", () => legalEntity.getLegalOptions(1)],
  ["listLegalRevisions", () => legalEntity.listLegalRevisions(1)],
  ["recordLegalRevision initial", () => legalEntity.recordLegalRevision(1, { amendment_kind: "INITIAL", effective_from: "2026-12-01", change_reason: "First statement", legal_name: "Synthetic Trust", entity_type: "PRIVATE_TRUST", registration_status: "NOT_REQUIRED" })],
  ["recordLegalRevision amendment", () => legalEntity.recordLegalRevision(1, { amendment_kind: "NAME_CHANGE", effective_from: "2026-12-02", change_reason: "Renamed", expected_revision_no: 1, legal_name: "Synthetic Trust Renamed", amendment_date: "2026-12-01", amendment_reference: "Deed 7" })],
  ["verifyLegalProfile", () => legalEntity.verifyLegalProfile(1, { expected_row_version: 1, verification_status: "INTERNALLY_REVIEWED", verification_notes: "Checked" })],
  ["listIdentifiers", () => legalEntity.listIdentifiers(1)],
  ["createIdentifier", () => legalEntity.createIdentifier(1, { identifier_type: "TAX_PAN", identifier_value: "ABCDE1234F", issuing_authority: "Synthetic Authority", jurisdiction: "IN", effective_from: "2026-12-01", effective_to: null, change_reason: "Recorded" })],
  ["verifyIdentifier", () => legalEntity.verifyIdentifier(1, 5, { expected_row_version: 1, verification_status: "INTERNALLY_REVIEWED", verification_notes: null })],
  ["retireIdentifier", () => legalEntity.retireIdentifier(1, 5, { expected_row_version: 1, change_reason: "No longer used" })],
  ["listProductTemplates", () => tpl.listProductTemplates(1)],
  ["listTemplates", () => tpl.listTemplates(1, { q: "x", status: "ACTIVE", limit: 20, offset: 0 })],
  ["createTemplate", () => tpl.createTemplate(1, { template_code: "T1", name: "Template", source_kind: "BLANK", structure: {}, description: null })],
  ["getTemplate", () => tpl.getTemplate(1, 4)],
  ["updateTemplate", () => tpl.updateTemplate(1, 4, { expected_row_version: 1, name: "N", description: null })],
  ["retireTemplate", () => tpl.retireTemplate(1, 4, { expected_row_version: 1, reason: "Obsolete" })],
  ["newDraftVersion", () => tpl.newDraftVersion(1, 4, { from_version_id: 7, version_label: "v2", change_note: null })],
  ["getVersion", () => tpl.getVersion(1, 4, 7)],
  ["updateDraft", () => tpl.updateDraft(1, 4, 7, { expected_row_version: 1, structure: { subjects: [{ subject_code: "MATH", name: "Mathematics" }] }, version_label: "v1", change_note: null })],
  ["publishVersion", () => tpl.publishVersion(1, 4, 7, 2)],
  ["listTrustAdoptions", () => tpl.listTrustAdoptions(1, { school_id: 2, template_id: 4, limit: 20, offset: 0 })],
  ["listPublishedForSchool", () => tpl.listPublishedForSchool(1, 2, { limit: 20, offset: 0 })],
  ["previewAdoption", () => tpl.previewAdoption(1, 2, { template_version_id: 7, config_code: "STD", name: "Std", effective_from: "2026-04-01", effective_to: null, activate: false })],
  ["adoptTemplate", () => tpl.adoptTemplate(1, 2, { template_version_id: 7, config_code: "STD", name: "Std", effective_from: "2026-04-01", effective_to: null, activate: false })],
  ["createTemplate (School snapshot)", () => tpl.createTemplate(1, { template_code: "S1", name: "Snap", source_kind: "SCHOOL_SNAPSHOT", school_id: 2, config_id: 3 })],
  ["listSchoolConfigs", () => tpl.listSchoolConfigs(1, 2)],
  ["listSchoolAdoptions", () => tpl.listSchoolAdoptions(1, 2, { limit: 20 })],
  // TRUST-019: Trust branding, the Trust logo, official identity and the School effective-branding read.
  ["listBranding", () => brand.listBranding(1)],
  ["createBranding", () => brand.createBranding(1, { display_name: "Synthetic Trust", secondary_display_name: null, tagline: "Learning", primary_color_hex: "#102C59", website: "https://trust.example", header_text: null, footer_text: null, logo_version_id: 3, effective_from: "2026-04-01", effective_to: null, change_reason: "Initial branding" })],
  ["getBranding", () => brand.getBranding(1, 5)],
  ["updateBranding", () => brand.updateBranding(1, 5, { expected_row_version: 1, display_name: "Synthetic Trust", tagline: null })],
  ["activateBranding", () => brand.activateBranding(1, 5, { expected_row_version: 2, replace_active: true })],
  ["retireBranding", () => brand.retireBranding(1, 5, { expected_row_version: 2 })],
  ["getIdentity", () => brand.getIdentity(1, "2026-12-01")],
  ["listLogoVersions", () => brand.listLogoVersions(1)],
  ["uploadLogo", () => brand.uploadLogo(1, { file: new File(["x"], "logo.png", { type: "image/png" }), change_reason: "First logo" })],
  ["downloadLogo", () => brand.downloadLogo(1, 2)],
  ["getSchoolEffectiveBranding", () => brand.getSchoolEffectiveBranding(1, 2, "2026-12-01")],
  ["downloadSchoolEffectiveLogo", () => brand.downloadSchoolEffectiveLogo(1, 2)],
  ["getDocOptions", () => docs.getDocOptions(1)],
  ["listDocuments", () => docs.listDocuments(1, { q: "reg", category: "TRUST_DEED", validity: "EXPIRED", status: "ACTIVE", attention: true, has_file: true, limit: 20, offset: 0 })],
  ["getDocument", () => docs.getDocument(1, 4)],
  ["createDocument", () => docs.createDocument(1, { category: "TRUST_DEED", title: "Deed", reference_number: "R-1", issuing_authority: "Registrar", issue_date: "2020-01-01", expiry_date: "2030-01-01", renewal_reminder_days: 30 })],
  ["updateDocument", () => docs.updateDocument(1, 4, { expected_row_version: 1, title: "Deed 2", change_reason: "typo", expiry_date: "2031-01-01" })],
  ["retireDocument", () => docs.retireDocument(1, 4, { expected_row_version: 1, change_reason: "Superseded" })],
  ["uploadVersion", () => docs.uploadVersion(1, 4, { file: new File(["x"], "a.pdf", { type: "application/pdf" }), change_reason: "Scan", expected_row_version: 1 })],
  ["recordRenewal", () => docs.recordRenewal(1, 4, { renewed_on: "2026-12-01", reason: "Renewed", expected_row_version: 1, expiry_date: "2032-01-01", renewal_reference: "RN-1", file: new File(["x"], "a.pdf", { type: "application/pdf" }) })],
  ["linkDocument", () => docs.linkDocument(1, 4, { resource_kind: "GOVERNING_BODY", target_id: 3, link_role: "EVIDENCE", document_version_id: null })],
  ["downloadDocument", () => docs.downloadDocument(1, 4, 9)],
  // SCH-021: regulatory profile and identifiers.
  ["getRegulatoryProfile", () => regulatory.getRegulatoryProfile(1, 2)],
  ["saveRegulatoryProfile", () => regulatory.saveRegulatoryProfile(1, 2, { establishment_precision: "YEAR_ONLY", establishment_year: 1990, establishment_date: null, management_classification: "Private", school_classification: null, regulatory_authorities: ["Synthetic Authority"], declared_grade_coverage: "1-10", change_reason: "Recorded", expected_row_version: 1 })],
  ["verifyRegulatoryProfile", () => regulatory.verifyRegulatoryProfile(1, 2, { expected_row_version: 1, verification_status: "INTERNALLY_REVIEWED", verification_notes: null })],
  ["listSchoolIdentifiers", () => regulatory.listSchoolIdentifiers(1, 2, "ACTIVE")],
  ["createSchoolIdentifier", () => regulatory.createSchoolIdentifier(1, 2, { identifier_type: "UDISE_PLUS", identifier_value: "24000000001", issuing_authority: "Synthetic Authority", jurisdiction: null, effective_from: "2026-04-01", effective_to: null, change_reason: "Recorded" })],
  ["verifySchoolIdentifier", () => regulatory.verifySchoolIdentifier(1, 2, 3, { expected_row_version: 1, verification_status: "INTERNALLY_REVIEWED", verification_notes: "n" })],
  ["retireSchoolIdentifier", () => regulatory.retireSchoolIdentifier(1, 2, 3, { expected_row_version: 1, change_reason: "Replaced" })],
  // SCH-022: affiliations, recognition and their evidence.
  ["listAffiliations", () => regulatory.listAffiliations(1, 2)],
  ["createAffiliation", () => regulatory.createAffiliation(1, 2, { record_kind: "AFFILIATION", authority_name: "Synthetic Board", affiliation_number: "A-1", category: null, applicable_levels: ["Primary"], effective_from: "2026-04-01", valid_until: "2027-03-31", renewal_due_on: "2027-01-01", conditions_text: null, change_reason: "Recorded" })],
  ["activateAffiliation", () => regulatory.activateAffiliation(1, 2, 3, { expected_row_version: 1 })],
  ["renewAffiliation", () => regulatory.renewAffiliation(1, 2, 3, { effective_from: "2026-04-01", valid_until: "2027-03-31", renewal_due_on: "2027-01-01", conditions_text: null, change_reason: "Recorded", expected_row_version: 1 })],
  ["verifyAffiliation", () => regulatory.verifyAffiliation(1, 2, 3, { expected_row_version: 1, verification_status: "INTERNALLY_REVIEWED" })],
  ["retireAffiliation", () => regulatory.retireAffiliation(1, 2, 3, { expected_row_version: 1, change_reason: "Ended" })],
  ["listAffiliationDocuments", () => schoolDocs.listAffiliationDocuments(1, 2, 3)],
  ["linkAffiliationDocument", () => schoolDocs.linkAffiliationDocument(1, 2, 3, { document_id: 4, document_version_id: 9, link_role: "EVIDENCE" })],
  // SCH-029: School compliance documents.
  ["listSchoolDocuments", () => schoolDocs.listSchoolDocuments(1, 2, { category: "FIRE_SAFETY", status: "ACTIVE" })],
  ["getSchoolDocument", () => schoolDocs.getSchoolDocument(1, 2, 4)],
  ["createSchoolDocument", () => schoolDocs.createSchoolDocument(1, 2, { category: "FIRE_SAFETY", title: "Fire certificate", issuing_authority: "A", reference_number: "R-1", issue_date: "2026-04-01", effective_from: "2026-04-01", expiry_date: "2027-03-31", renewal_due_on: "2027-01-01", renewal_reminder_days: "30", responsible_membership_id: "5", conditions_text: "c", file: new File(["x"], "a.pdf", { type: "application/pdf" }) })],
  ["uploadSchoolDocumentVersion", () => schoolDocs.uploadSchoolDocumentVersion(1, 2, 4, { file: new File(["x"], "a.pdf", { type: "application/pdf" }), change_reason: "Renewed", expected_row_version: 1, expiry_date: "2028-03-31", renewal_due_on: "2028-01-01" })],
  ["verifySchoolDocument", () => schoolDocs.verifySchoolDocument(1, 2, 4, { expected_row_version: 1, verification_status: "INTERNALLY_REVIEWED", verification_notes: null })],
  ["updateSchoolDocument", () => schoolDocs.updateSchoolDocument(1, 2, 4, { expected_row_version: 1, change_reason: "R", title: "T", expiry_date: null })],
  ["listResponsibleOfficers", () => schoolDocs.listResponsibleOfficers(1, 2)],
  ["removeAffiliationDocument", () => schoolDocs.removeAffiliationDocument(1, 2, 3, 5, { reason: "R" })],
  ["listRequirements (Trust)", () => requirements.listRequirements(1, null)],
  ["createRequirement (Trust)", () => requirements.createRequirement(1, null, { ...requirementBody, requirement_code: "FIRE_NOC" })],
  ["supersedeRequirement (Trust)", () => requirements.supersedeRequirement(1, null, 3, requirementBody)],
  ["activateRequirement (Trust)", () => requirements.activateRequirement(1, null, 3, { expected_row_version: 1 })],
  ["retireRequirement (Trust)", () => requirements.retireRequirement(1, null, 3, { expected_row_version: 1, change_reason: "R" })],
  ["listRequirements (School)", () => requirements.listRequirements(1, 2)],
  ["createRequirement (School)", () => requirements.createRequirement(1, 2, { ...requirementBody, requirement_code: "FIRE_NOC" })],
  ["supersedeRequirement (School)", () => requirements.supersedeRequirement(1, 2, 3, requirementBody)],
  ["activateRequirement (School)", () => requirements.activateRequirement(1, 2, 3, { expected_row_version: 1 })],
  ["retireRequirement (School)", () => requirements.retireRequirement(1, 2, 3, { expected_row_version: 1, change_reason: "R" })],
  ["getSchoolCompliance", () => requirements.getSchoolCompliance(1, 2)],
  ["listRequirementEvidence", () => requirements.listRequirementEvidence(1, 2, 3)],
  ["addRequirementEvidence", () => requirements.addRequirementEvidence(1, 2, 3, { document_id: 4 })],
  ["removeRequirementEvidence", () => requirements.removeRequirementEvidence(1, 2, 5, { reason: "R" })],
  ["retireSchoolDocument", () => schoolDocs.retireSchoolDocument(1, 2, 4, { expected_row_version: 1, change_reason: "Superseded" })],
  ["downloadSchoolDocument", () => schoolDocs.downloadSchoolDocument(1, 2, 4, 9)],
  ["getGovOptions", () => gov.getGovOptions(1)],
  ["getRegister", () => gov.getRegister(1, "2026-12-01")],
  ["listBodies", () => gov.listBodies(1, "ACTIVE")],
  ["createBody", () => gov.createBody(1, { body_code: "BOT", name: "Board", body_type: "BOARD_OF_TRUSTEES", description: null, established_on: "2020-01-01" })],
  ["updateBody", () => gov.updateBody(1, 3, { expected_row_version: 1, name: "Board 2", description: null })],
  ["retireBody", () => gov.retireBody(1, 3, 1)],
  ["listGovMembers", () => gov.listGovMembers(1, "ACTIVE")],
  ["createGovMember", () => gov.createGovMember(1, { full_name: "Synthetic Person", contact_email: null, membership_id: null })],
  ["updateGovMember", () => gov.updateGovMember(1, 4, { expected_row_version: 1, occupation: "Teacher", status: "ACTIVE" })],
  ["listAppointments", () => gov.listAppointments(1, { body_id: 3, person_id: 4, state: "CURRENT", as_of: "2026-12-01", representatives_only: true, office_bearers_only: true })],
  ["createAppointment", () => gov.createAppointment(1, { body_id: 3, person_id: 4, designation: "Trustee", effective_from: "2026-12-01", is_authorized_representative: true, representation_purpose: "Bank liaison" })],
  ["updateAppointment", () => gov.updateAppointment(1, 6, { expected_row_version: 1, notes: "n", effective_to: "2027-01-01", change_reason: "Extended" })],
  ["endAppointment", () => gov.endAppointment(1, 6, { expected_row_version: 1, cessation_kind: "RESIGNED", cessation_date: "2026-12-10", reason: "Moved" })],
  ["cancelAppointment", () => gov.cancelAppointment(1, 6, { expected_row_version: 1, reason: "Not needed" })],
  ["logout", () => auth.logout()],
  ["loginWithPassword username", () => auth.loginWithPassword("username", "synthetic.user", "a long synthetic passphrase")],
  ["loginWithPassword email", () => auth.loginWithPassword("email", email, "a long synthetic passphrase")],
  ["loginWithPassword mobile", () => auth.loginWithPassword("mobile", "+919800000000", "a long synthetic passphrase")],
  ["requestLoginOtp email", () => auth.requestLoginOtp("EMAIL", email)],
  ["requestLoginOtp sms", () => auth.requestLoginOtp("SMS", "+919800000000")],
  ["verifyLoginOtp email", () => auth.verifyLoginOtp("EMAIL", email, "123456")],
  ["verifyLoginOtp sms", () => auth.verifyLoginOtp("SMS", "+919800000000", "123456")],
  ["checkUsername", () => auth.checkUsername("new.person")],
  [
    "registerWithUsername",
    () =>
      auth.registerWithUsername({
        first_name: "N",
        last_name: "U",
        username: "new.person",
        password: "a long synthetic passphrase",
        password_confirmation: "a long synthetic passphrase",
      }),
  ],
  ["startContactRegistration email", () => auth.startContactRegistration("EMAIL", { first_name: "N", last_name: "U", target: email })],
  ["startContactRegistration sms", () => auth.startContactRegistration("SMS", { first_name: "N", last_name: "U", target: "+919800000000" })],
  ["requestRegistrationOtp email", () => auth.requestRegistrationOtp("EMAIL", "intent")],
  ["requestRegistrationOtp sms", () => auth.requestRegistrationOtp("SMS", "intent")],
  ["completeRegistration email", () => auth.completeRegistration("EMAIL", "intent", "123456")],
  ["completeRegistration sms", () => auth.completeRegistration("SMS", "intent", "123456")],
  ["forgotPassword", () => auth.forgotPassword(email)],
  ["resetPassword", () => auth.resetPassword({ token: "t", new_password: "a long synthetic passphrase", new_password_confirmation: "a long synthetic passphrase" })],
  ["changePassword", () => auth.changePassword({ current_password: "a long synthetic passphrase", new_password: "another long synthetic one", new_password_confirmation: "another long synthetic one" })],
  ["requestReauthOtp", () => auth.requestReauthOtp("EMAIL")],
  ["reauthenticate password", () => auth.reauthenticate({ password: "a long synthetic passphrase" })],
  ["reauthenticate otp", () => auth.reauthenticate({ otp_channel: "EMAIL", otp_code: "123456" })],
  ["getContacts", () => auth.getContacts()],
  ["linkContact email", () => auth.linkContact("EMAIL", email)],
  ["linkContact sms", () => auth.linkContact("SMS", "+919800000000")],
  ["verifyContact email", () => auth.verifyContact("EMAIL", email, "123456")],
  ["verifyContact sms", () => auth.verifyContact("SMS", "+919800000000", "123456")],
  ["listSessions", () => auth.listSessions()],
  ["revokeSession", () => auth.revokeSession(7002)],
  ["checkInvitation", () => auth.checkInvitation("valid-token")],
  ["acceptInvitation", () => auth.acceptInvitation("valid-token")],
  ["listMyInvitations", () => auth.listMyInvitations()],
  ["acceptMyInvitation", () => auth.acceptMyInvitation(7)],
  ["listOrganizations", () => api.listOrganizations()],
  ["getOrganization", () => api.getOrganization(9001)],
  [
    "registerOrganization",
    () =>
      api.registerOrganization(
        { legal_name: "a", display_name: "b", timezone: "Asia/Kolkata" },
        "k",
      ),
  ],
  ["updateOrganization", () => api.updateOrganization(9001, 1, { contact_phone: null })],
  ["activate", () => api.setOrganizationActive(9001, true, version)],
  ["deactivate", () => api.setOrganizationActive(9001, false, version)],
  ["listSuperAdmins", () => api.listSuperAdmins(9001)],
  ["appointFirstSuperAdmin", () => api.appointFirstSuperAdmin(9001, email)],
  ["listSuperAdminInvitations", () => api.listSuperAdminInvitations(9001)],
  ["inviteSuperAdmin", () => api.inviteSuperAdmin(9001, { invited_email: email, expires_at: "x" })],
  ["revokeSuperAdminInvitation", () => api.revokeSuperAdminInvitation(9001, 200)],
  ["revokeSuperAdmin", () => api.revokeSuperAdmin(9001, 100, 1)],
  ["listMembers", () => api.listMembers(9001)],
  ["listMembers at school", () => api.listMembers(9001, 17)],
  ["getMember at school", () => api.getMember(9001, 2, 17)],
  ["listMemberInvitations at school", () => api.listMemberInvitations(9001, 17)],
  ["getMember", () => api.getMember(9001, 2)],
  ["listMemberInvitations", () => api.listMemberInvitations(9001)],
  [
    "inviteMember",
    () => api.inviteMember(9001, { invited_email: email, role_id: 11, ...scope, expires_at: "x" }),
  ],
  ["revokeMemberInvitation", () => api.revokeMemberInvitation(9001, 201)],
  ["revokeMember", () => api.revokeMember(9001, 2, 1)],
  ["listPermissions", () => api.listPermissions(9001)],
  ["listRoles", () => api.listRoles(9001)],
  ["updateSchool", () => api.updateSchool(9001, 17, 1, { display_name: "Example School" })],
  ["listSchoolCampuses", () => api.listSchoolCampuses(9001, 17)],
  ["getSchoolCampus", () => api.getSchoolCampus(9001, 17, 4)],
  ["listRoles at school", () => api.listRoles(9001, 17)],
  ["listPermissions at school", () => api.listPermissions(9001, 17)],
  ["getRole at school", () => api.getRole(9001, 11, 17)],
  ["listRoleAssignments at school", () => api.listRoleAssignments(9001, { schoolId: 17 })],
  ["getRole", () => api.getRole(9001, 11)],
  ["createRole", () => api.createRole(9001, { role_code: "A", display_name: "A", permissions: [] })],
  ["updateRole", () => api.updateRole(9001, 11, { expected_row_version: 2, status: "INACTIVE" })],
  ["listRoleAssignments", () => api.listRoleAssignments(9001, { membershipId: 2 })],
  [
    "assignRole",
    () => api.assignRole(9001, { membership_id: 2, role_id: 12, ...scope, ends_at: null }),
  ],
  ["revokeRoleAssignment", () => api.revokeRoleAssignment(9001, 101, 4)],
  [
    "onboardStandaloneSchool",
    () => api.onboardStandaloneSchool({ school_code: "V1", legal_name: "a", display_name: "b", timezone: "Asia/Kolkata", contact_email: email }, "k"),
  ],
  ["getSchool", () => api.getSchool(9001, 301)],
  ["pageSchools", () => api.pageSchools(9001, 25, 0)],
  ["transitionSchool", () => api.transitionSchool(9001, 17, { target_status: "INACTIVE", reason: "Example", expected_row_version: 1 })],
  ["getWorkingDay", () => api.getWorkingDay(9001, 17, "2026-12-18")],
  ["createSchool", () => api.createSchool(9001, { school_code: "S9", legal_name: "a", display_name: "b" })],
  ["listSupportGrants", () => api.listSupportGrants(9001)],
  [
    "authorizeSupportGrant",
    () => api.authorizeSupportGrant(9001, { operator_user_id: 5, reason: "r", actions: ["school.view"], ...scope, expires_at: "2099-01-01T00:00:00Z" }, "k"),
  ],
  ["revokeSupportGrant", () => api.revokeSupportGrant(9001, 500)],
  ["listApprovalTypes", () => api.listApprovalTypes(9001)],
  ["pageApprovals", () => api.pageApprovals(9001, { status: "PENDING", limit: 25, offset: 0 })],
  ["getApproval", () => api.getApproval(9001, 1)],
  ["getApproval at school", () => api.getApproval(9001, 1, 17)],
  ["approve", () => api.decideApproval(9001, 1, "approve", null)],
  ["reject", () => api.decideApproval(9001, 1, "reject", null)],
  ["cancel", () => api.decideApproval(9001, 1, "cancel", null)],
  [
    "createApproval",
    () => api.createApproval(9001, { request_type: "T", target_kind: "K", target_id: null, requested_action: "A", reason: "r", ...scope }, "k"),
  ],
  ["listPublicLegalDocuments", () => legal.listPublicLegalDocuments()],
  ["updateOwnName", () => updateOwnName({ first_name: "A", last_name: "B" })],
  ["getPublicLegalDocument", () => legal.getPublicLegalDocument("PRIVACY_POLICY")],
  ["getPublicLegalDocumentVersions", () => legal.getPublicLegalDocumentVersions("PRIVACY_POLICY")],
  ["getPublicLegalVersion", () => legal.getPublicLegalVersion(1)],
  ["getRegistrationRequirements", () => legal.getRegistrationRequirements()],
  ["listProcessingPurposes", () => legal.listProcessingPurposes()],
  ["getAccountLegalStatus", () => legal.getAccountLegalStatus()],
  [
    "confirmAccountLegalAcceptances",
    () => legal.confirmAccountLegalAcceptances([{ document_version_id: 1, action: "ACKNOWLEDGED" }]),
  ],
  ["listAccountConsents", () => legal.listAccountConsents()],
  ["listAccountConsentHistory", () => legal.listAccountConsentHistory()],
  ["grantAccountConsent", () => legal.grantAccountConsent("MARKETING", 1)],
  ["withdrawAccountConsent", () => legal.withdrawAccountConsent("MARKETING")],
  [
    "submitAccountPrivacyRequest",
    () =>
      legal.submitAccountPrivacyRequest({
        category: "ACCESS",
        processing_context: "PLATFORM_ACCOUNT",
        organization_id: null,
        details: "Request details",
      }),
  ],
  ["listAccountPrivacyRequests", () => legal.listAccountPrivacyRequests()],
  ["getAccountPrivacyRequest", () => legal.getAccountPrivacyRequest(1)],
  ["withdrawAccountPrivacyRequest", () => legal.withdrawAccountPrivacyRequest(1, 1)],
  ["replyToAccountPrivacyRequest", () => legal.replyToAccountPrivacyRequest(1, "Reply", 1)],
  ["listOrganizationPrivacyRequests", () => legal.listOrganizationPrivacyRequests(9001, { limit: 25, offset: 0 })],
  ["getOrganizationPrivacyRequest", () => legal.getOrganizationPrivacyRequest(9001, 1)],
  [
    "transitionOrganizationPrivacyRequest",
    () =>
      legal.transitionOrganizationPrivacyRequest(9001, 1, {
        to_status: "IN_REVIEW",
        note: "Reviewing",
        expected_row_version: 1,
      }),
  ],
  ["listOrganizationAdminInvitations", () => platform.listOrganizationAdminInvitations(9001, { status: "PENDING", offset: 0 })],
  ["listPlatformOperators", () => platform.listPlatformOperators({ limit: 20, offset: 0 })],
  ["listOperatorInvitations", () => platform.listOperatorInvitations({ status: "PENDING", offset: 0 })],
  ["getOperatorInvitation", () => platform.getOperatorInvitation(1)],
  ["issueOperatorInvitation", () => platform.issueOperatorInvitation({ email, roles: ["PLATFORM_SUPPORT"] })],
  ["resendOperatorInvitation", () => platform.resendOperatorInvitation(1)],
  ["revokeOperatorInvitation", () => platform.revokeOperatorInvitation(1, { reason: "r" })],
  ["acceptOperatorInvitation", () => platform.acceptOperatorInvitation({ token: "tok" })],
  ["activatePlatformOperator", () => platform.activatePlatformOperator(1, { reason: "r" })],
  ["suspendPlatformOperator", () => platform.suspendPlatformOperator(1, { reason: "r" })],
  ["listPlatformRoles", () => platform.listPlatformRoles()],
  ["getOperatorRoles", () => platform.getOperatorRoles(1)],
  ["grantOperatorRole", () => platform.grantOperatorRole(1, { role_code: "PLATFORM_SUPPORT", reason: "r" })],
  ["revokeOperatorRole", () => platform.revokeOperatorRole(1, { role_code: "PLATFORM_SUPPORT", reason: "r" })],
  ["getOperatorRecoveryStatus", () => platform.getOperatorRecoveryStatus(1)],
  ["resetOperatorRecoverySessions", () => platform.resetOperatorRecoverySessions(1, { reason: "r" })],
  ["listRecoveryCases", () => platform.listRecoveryCases({ organization_id: 9001, status: "REQUESTED", offset: 0 })],
  ["createRecoveryCase", () => platform.createRecoveryCase({ organization_id: 9001, suspension_id: 1, case_reference: "RC-1", justification: "j" })],
  ["decideRecoveryCase", () => platform.decideRecoveryCase(1, { decision: "APPROVED", reason: "r" })],
  ["listPlatformSecurityEvents", () => platform.listPlatformSecurityEvents({ category: "AUTHENTICATION", outcome: "DENIED", offset: 0 })],
  ["listPlatformSupportGrants", () => platform.listPlatformSupportGrants({ limit: 20, offset: 0 })],
  ["listEmergencySuspensions", () => platform.listEmergencySuspensions({ status: "ACTIVE", offset: 0 })],
  ["listOverdueEmergencySuspensions", () => platform.listOverdueEmergencySuspensions()],
  ["getEmergencySuspension", () => platform.getEmergencySuspension(1)],
  ["createEmergencySuspension", () => platform.createEmergencySuspension({ organization_id: 9001, user_id: 1, incident_reference: "INC-1", reason: "r", confidential: false })],
  ["reviewEmergencySuspension", () => platform.reviewEmergencySuspension(1, { outcome: "CONTINUE", reason: "r" })],
  ["listPlatformApprovals", () => platform.listPlatformApprovals({ status: "PENDING", offset: 0 })],
];

/** The published operation a request resolves to; literal segments beat parameters. */
function operationFor(method: string, path: string) {
  const clean = `/api/v1${path.split("?")[0]}`;
  const template = Object.keys(paths).find(
    (candidate) =>
      paths[candidate][method.toLowerCase()] &&
      new RegExp(`^${candidate.replace(/\{[^}]+\}/g, "[^/]+")}$`).test(clean),
  );
  return template ? paths[template][method.toLowerCase()] : null;
}

describe("API contract", () => {
  it.each(CALLS)("%s matches an endpoint, its body and its query", async (_name, call) => {
    const mock = mockApi();
    await call();
    const { method, path, body } = mock.sent()[0];
    const operation = operationFor(method, path);
    expect(operation, `${method} ${path}`).toBeTruthy();

    const content = operation!.requestBody?.content;
    const ref = (content?.["application/json"] ?? content?.["multipart/form-data"])?.schema.$ref;
    if (!ref) {
      expect(body).toBeUndefined();
    } else {
      const schema = schemas[ref.split("/").at(-1)!];
      const sent = Object.keys(body!);
      expect(Object.keys(schema.properties!)).toEqual(expect.arrayContaining(sent));
      expect(sent).toEqual(expect.arrayContaining(schema.required ?? []));
    }

    const allowed = (operation!.parameters ?? []).filter((p) => p.in === "query").map((p) => p.name);
    for (const key of new URLSearchParams(path.split("?")[1]).keys()) {
      expect(allowed).toContain(key);
    }
  });

  it("covers every Trust, session and invitation operation the backend publishes", async () => {
    const mock = mockApi();
    forgetLoginCsrf();
    for (const [name, call] of CALLS) if (name !== "logout") await call();
    await auth.logout();
    const used = new Set(mock.calls.map((c) => operationFor(c.method, c.path)));
    const unused = Object.entries(paths)
      // The callback belongs to the identity provider integration, not yet chosen.
      // /auth/login/username is kept for backward compatibility only; this client signs in
      // through /auth/login/password (AUTH-CLOSURE-001).
      .filter(([path]) => /^\/api\/v1\/(organizations|invitations|auth(?!\/callback|\/login$|\/login\/username$))/.test(path))
      .flatMap(([path, methods]) =>
        Object.entries(methods)
          .filter(([, operation]) => !used.has(operation))
          .map(([method]) => `${method} ${path}`),
      );
    const known = new Set<string>(baseline.operations);
    const uncovered = unused.map((u) => u.replace(/^\w+/, (m) => m.toUpperCase()));
    // Uncovered operations must be in the approved temporary baseline (uncovered-operations.json).
    expect(uncovered.filter((u) => !known.has(u)), "new uncovered operations").toEqual([]);
    // Baseline entries must still be uncovered, exist in openapi.json and appear once, so it cannot go stale.
    expect([...known].filter((k) => !uncovered.includes(k)), "stale baseline entries").toEqual([]);
    expect(baseline.operations.length, "duplicate baseline entries").toBe(known.size);
    expect(baseline._baselineCount, "declared baseline count").toBe(known.size);
  });

  it("fetches the CSRF token first and sends it in the published header", async () => {
    const mock = mockApi();
    await api.setOrganizationActive(9001, true, version);
    expect(mock.calls[0].path).toBe("/auth/csrf");
    expect(mock.calls[1].headers["X-CSRF-Token"]).toBe(mock.data.csrf);
  });

  it("reads zone-less server timestamps as UTC", () => {
    expect(parseInstant("2026-12-01T20:00:00").toISOString()).toBe("2026-12-01T20:00:00.000Z");
    expect(parseInstant("2026-12-01T20:00:00+05:30").toISOString()).toBe(
      "2026-12-01T14:30:00.000Z",
    );
    expect(formatDate(null)).toBe("—");
  });
});
