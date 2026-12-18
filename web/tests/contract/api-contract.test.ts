/**
 * Every client call must match the backend's OpenAPI document. `openapi.json` is a
 * snapshot of `app.openapi()`; regenerate it from backend/ when the API changes:
 *   uv run --frozen python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=1, sort_keys=True))" > ../web/tests/contract/openapi.json
 */
import { describe, expect, it } from "vitest";

import * as auth from "@/lib/api/auth";
import * as legal from "@/lib/api/legal";
import * as gov from "@/lib/api/governance-register";
import * as docs from "@/lib/api/trust-documents";
import * as tpl from "@/lib/api/trust-templates";
import * as brand from "@/lib/api/trust-branding";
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

const CALLS: [string, () => Promise<unknown>][] = [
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
