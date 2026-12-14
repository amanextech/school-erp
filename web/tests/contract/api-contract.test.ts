/**
 * Every client call must match the backend's OpenAPI document. `openapi.json` is a
 * snapshot of `app.openapi()`; regenerate it from backend/ when the API changes:
 *   uv run --frozen python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=1, sort_keys=True))" > ../web/tests/contract/openapi.json
 */
import { describe, expect, it } from "vitest";

import * as auth from "@/lib/api/auth";
import * as legal from "@/lib/api/legal";
import * as api from "@/lib/api/organizations";
import * as platform from "@/lib/api/platform";
import { updateOwnName } from "@/lib/api/platform";
import { forgetLoginCsrf } from "@/lib/api/client";
import { formatDate, parseInstant } from "@/lib/format";

import { mockApi } from "../support/harness";
import spec from "./openapi.json";

type Schema = { properties?: Record<string, unknown>; required?: string[] };
type Operation = {
  requestBody?: { content: { "application/json": { schema: { $ref: string } } } };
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

    const ref = operation!.requestBody?.content["application/json"].schema.$ref;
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
    expect(unused).toEqual([]);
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
