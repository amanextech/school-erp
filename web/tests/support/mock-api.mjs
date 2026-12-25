/**
 * SYNTHETIC test double of the Trust API. Test-only: nothing under src/ imports it.
 * It copies response shapes, not authorization or business rules, so passing against
 * it says nothing about the real backend or MariaDB.
 */

const AT = "2026-12-01T09:00:00";

export function createData() {
  const organization = (id, display_name, extra = {}) => ({
    id,
    organization_type: "TRUST",
    onboarding_status: "COMPLETE",
    legal_name: `${display_name} Trust (Synthetic)`,
    display_name,
    timezone: "Asia/Kolkata",
    contact_email: null,
    contact_phone: null,
    contact_address: null,
    status: "ACTIVE",
    created_at: AT,
    updated_at: AT,
    row_version: 1,
    ...extra,
  });
  const member = (membership_id, login_email, extra = {}) => ({
    membership_id,
    organization_id: 9001,
    user_id: membership_id + 500,
    login_email,
    membership_status: "ACTIVE",
    account_status: "ACTIVE",
    joined_at: AT,
    revoked_at: null,
    created_at: AT,
    updated_at: AT,
    row_version: 3,
    ...extra,
  });
  const permission = (id, code, description, school_applicable) => ({
    id,
    code,
    resource: code.split(".")[0],
    action: code.split(".")[1],
    description,
    school_applicable,
    module_code: "FOUNDATION",
    scope_applicability: school_applicable ? "SCHOOL_APPLICABLE" : "TRUST_ONLY",
    protected_governance: false,
    access_administration: false,
    sensitive_data: false,
    governed_approval: false,
    general_delegation: "ELIGIBLE",
  });
  const role = (id, display_name, permissions, extra = {}) => ({
    id,
    organization_id: 9001,
    role_code: display_name.toUpperCase().replaceAll(" ", "_"),
    display_name,
    is_system_role: false,
    status: "ACTIVE",
    template_code: null,
    permissions,
    created_at: AT,
    updated_at: AT,
    row_version: 2,
    ...extra,
  });
  const assignment = (id, membership_id, role_id) => ({
    id,
    is_governing_principal: false,
    organization_id: 9001,
    membership_id,
    role_id,
    scope_type: "TENANT",
    school_id: null,
    starts_at: AT,
    ends_at: null,
    status: "ACTIVE",
    created_at: AT,
    updated_at: AT,
    row_version: 4,
  });
  const invitation = (id, invited_email, role_id) => ({
    id,
    organization_id: 9001,
    invited_email,
    role_id,
    scope_type: "TENANT",
    status: "PENDING",
    expires_at: "2099-01-01T00:00:00",
    accepted_at: null,
    revoked_at: null,
    created_at: AT,
  });

  return {
    // Who the synthetic session belongs to: superadmin, viewer, owner or signed_out.
    persona: "superadmin",
    // The persona a successful sign-in becomes (owner_pending: an operator who has not
    // verified the login email yet).
    loginPersona: "superadmin",
    sessionId: 7001,
    csrf: "csrf-synthetic-1",
    loginConfigured: false,
    loginCsrf: "login-csrf-synthetic-1",
    // Synthetic credentials for the public flows. Test-only; nothing under src/ knows them.
    goodUsername: "synthetic.user",
    goodPassword: "a long synthetic passphrase",
    goodOtp: "123456",
    goodRecoveryToken: "good-recovery-token",
    // Whether the signed-in person has recently confirmed their identity.
    fresh: true,
    contacts: { has_verified_email: true, masked_email: "t***@example.test", has_verified_mobile: false, masked_mobile: null },
    sessions: [
      { id: 7001, status: "ACTIVE", auth_method: "PASSWORD", reauthenticated_at: AT, issued_at: AT, last_activity_at: AT, expires_at: "2099-01-01T00:00:00", is_current: true },
      { id: 7002, status: "ACTIVE", auth_method: "EMAIL_OTP", reauthenticated_at: null, issued_at: AT, last_activity_at: AT, expires_at: "2099-01-01T00:00:00", is_current: false },
    ],
    // Approval types the backend registers. Empty, as in production.
    approvalTypes: /** @type {any[]} */ ([]),
    approvals: /** @type {any[]} */ ([]),
    grants: /** @type {any[]} */ ([]),
    sodRules: /** @type {any[]} */ ([]),
    interruptOnboarding: false,
    onboardingCalls: 0,
    schools: [
      { id: 301, organization_id: 9001, school_code: "S1", legal_name: "Synthetic School One", display_name: "School One", contact_email: null, contact_phone: null, contact_address: null, status: "ACTIVE", created_at: AT, updated_at: AT, row_version: 1 },
    ],
    invitationEmailVerified: true,
    organizations: [
      organization(9001, "Saraswati Vidya Mandal", { contact_email: "office@example.test" }),
      organization(9002, "Navjivan Education Society"),
    ],
    members: [
      member(1, "trustee@example.test"),
      member(2, "clerk@example.test"),
      member(3, "former@example.test", { membership_status: "REVOKED", revoked_at: AT }),
    ],
    permissions: [
      permission(1, "organization.view", "View the organization", true),
      permission(2, "organization.manage", "Change organization details", false),
      permission(3, "membership.view", "View members", true),
      permission(4, "role.view", "View roles and who holds them", true),
    ],
    roles: [
      role(10, "Tenant Super Admin", ["organization.view", "organization.manage"], {
        is_system_role: true,
        role_code: "TENANT_SUPER_ADMIN",
      }),
      role(11, "Office Clerk", ["organization.view", "membership.view"]),
      role(12, "Trust Editor", ["organization.manage"]),
    ],
    assignments: [assignment(100, 1, 10), assignment(101, 2, 11)],
    adminInvitations: [invitation(200, "second.trustee@example.test", 10)],
    myInvitations: /** @type {Record<string, unknown>[]} */ ([]),
    memberInvitations: [invitation(201, "new.teacher@example.test", 11)],
  };
}

const ok = (body, status = 200) => ({ status, body });
const refuse = (status, code, message) => ok({ code, message, details: null }, status);
const LATER = "2099-01-01T00:00:00";

export const ALL_PERMISSIONS = [
  "organization.view", "organization.manage", "school.view", "school.create", "school.manage",
  "school.administer", "campus.view", "campus.manage", "campus_assignment.manage",
  "membership.view", "membership.manage", "role.view", "role.manage", "role.assign",
  "support_grant.view", "support_grant.authorize", "audit.view",
];
const VIEW_ONLY = ["organization.view", "membership.view", "role.view"];

const session = (data) => ({
  id: data.sessionId,
  status: "ACTIVE",
  issued_at: AT,
  last_activity_at: AT,
  expires_at: LATER,
  idle_expires_at: null,
  auth_method: /** @type {"PASSWORD"} */ ("PASSWORD"),
  reauthenticated_at: AT,
  reauth_expires_at: LATER,
  reauth_fresh: true,
  redirect_to: null,
});

/** The /auth/me answer for the current synthetic persona. */
export function meFor(data) {
  const [userId, email, membershipId, permissions] = {
    superadmin: [501, "trustee@example.test", 1, ALL_PERMISSIONS],
    viewer: [502, "clerk@example.test", 2, VIEW_ONLY],
    owner: [900, "owner@platform.example.test", null, []],
    owner_pending: [901, "owner@platform.example.test", null, []],
  }[data.persona];
  const pending = data.persona === "owner_pending";
  const operator = data.persona === "owner" || pending;
  return {
    user: {
      id: userId,
      username: null,
      first_name: data.profileName?.first_name ?? "Synthetic",
      last_name: data.profileName?.last_name ?? "User",
      login_email: email,
      email_verified: data.invitationEmailVerified,
      mobile_number: null,
      mobile_verified: false,
      account_status: "ACTIVE",
    },
    session: session(data),
    is_platform_operator: operator,
    platform_roles: operator && !pending ? ["PLATFORM_OWNER"] : [],
    platform_activation_pending: pending,
    memberships: operator
      ? []
      : data.organizations.map((trust) => ({
          organization_id: trust.id,
          legal_name: trust.legal_name,
          display_name: trust.display_name,
          organization_status: trust.status,
          organization_type: trust.organization_type,
          membership_id: membershipId,
          membership_status: "ACTIVE",
          tenant_permissions: permissions,
          school_permissions: {},
        })),
  };
}

const CLOSED_INVITATIONS = {
  "expired-token": "INVITATION_EXPIRED",
  "revoked-token": "INVITATION_REVOKED",
  "used-token": "INVITATION_ACCEPTED",
};

/** Session, CSRF and invitation routes. Returns null for anything else. */
function authRoute(data, route, body, orgId) {
  const signedOut = data.persona === "signed_out";
  const unauthenticated = () => refuse(401, "UNAUTHENTICATED", "Authentication is required.");
  switch (route) {
    case "GET /auth/login":
      return data.loginConfigured
        ? ok({}, 302)
        : refuse(503, "IDP_NOT_CONFIGURED", "External identity provider is not configured.");
    case "GET /auth/login/csrf":
      return ok({ csrf_token: data.loginCsrf, header_name: "X-CSRF-Token", expires_at: LATER });
    case "POST /auth/login/username":
      if (body.username === data.goodUsername && body.password === data.goodPassword) {
        data.persona = data.loginPersona;
        return ok(session(data));
      }
      return refuse(401, "INVALID_CREDENTIALS", "Invalid credentials.");
    case "POST /auth/login/password":
      if (!["username", "email", "mobile"].includes(body.identifier_type)) {
        return refuse(422, "VALIDATION_ERROR", "Request validation failed.");
      }
      if (
        body.password === data.goodPassword &&
        (body.identifier_type !== "username" || body.identifier === data.goodUsername)
      ) {
        data.persona = data.loginPersona;
        return ok(session(data));
      }
      return refuse(401, "INVALID_CREDENTIALS", "Invalid sign-in details or password.");
    case "POST /auth/login/email/otp":
    case "POST /auth/login/mobile/otp":
      return ok(
        {
          status: "OTP_REQUESTED",
          message: "If the details match an account, a code has been requested.",
          masked_email: route.includes("email") ? "t***@example.test" : null,
          masked_mobile: route.includes("mobile") ? "******1234" : null,
          expires_at: LATER,
          resend_available_at: AT,
        },
        202,
      );
    case "POST /auth/login/email/verify":
    case "POST /auth/login/mobile/verify":
      // As the real backend answers: a wrong sign-in code is the generic credentials error.
      if (body.otp_code !== data.goodOtp) return refuse(401, "INVALID_CREDENTIALS", "Invalid email address or verification code.");
      data.persona = data.loginPersona;
      return ok(session(data));
    case "POST /auth/username-availability":
      return ok({ username: body.username, available: body.username !== "taken", reason: body.username === "taken" ? "Already in use." : null });
    case "POST /auth/register/username":
      return body.username === "taken"
        ? refuse(409, "CONFLICT", "That username is already in use.")
        : ok({ user_id: 7777, username: body.username, first_name: body.first_name, last_name: body.last_name, account_status: "ACTIVE", registration_status: "REGISTERED" }, 201);
    case "POST /auth/register/email":
    case "POST /auth/register/mobile":
      return ok({ registration_status: "PENDING_VERIFICATION", next_step: "OTP", otp_available: true, masked_email: "n***@example.test", masked_mobile: "******5678", expires_at: LATER, intent_token: "intent-synthetic-1" }, 202);
    case "POST /auth/register/email/otp":
    case "POST /auth/register/mobile/otp":
      return ok({ status: "OTP_SENT", masked_email: "n***@example.test", masked_mobile: "******5678", expires_at: LATER, resend_available_at: AT }, 202);
    case "POST /auth/register/email/verify":
    case "POST /auth/register/mobile/verify":
      return body.otp_code === data.goodOtp
        ? ok({ user_id: 7778, first_name: "N", last_name: "U", account_status: "ACTIVE", registration_status: "REGISTERED" }, 201)
        : refuse(401, "INVALID_OTP", "Invalid or expired code.");
    case "POST /auth/password/forgot":
      return ok({ status: "ACCEPTED", message: "If the details match an account, instructions have been sent." }, 202);
    case "POST /auth/password/reset":
      return body.token === data.goodRecoveryToken
        ? ok({ status: "PASSWORD_RESET", message: "Your password was changed." })
        : refuse(401, "INVALID_RECOVERY_TOKEN", "Invalid token.");
    case "GET /auth/me":
      return signedOut ? unauthenticated() : ok(meFor(data));
    case "GET /auth/session":
      return signedOut ? unauthenticated() : ok(session(data));
    case "GET /auth/csrf":
      return signedOut
        ? unauthenticated()
        : ok({ csrf_token: data.csrf, header_name: "X-CSRF-Token", expires_at: LATER });
    case "POST /auth/logout":
      data.persona = "signed_out";
      return ok({ status: "signed_out" });
    case "GET /auth/capabilities":
      return ok({ email_codes: true, mobile_codes: true, sms_recovery: false, assisted_recovery: true });
    case "GET /auth/contacts":
      return signedOut ? unauthenticated() : ok(data.contacts);
    case "POST /auth/contacts/email/link":
    case "POST /auth/contacts/mobile/link":
      if (signedOut) return unauthenticated();
      if (!data.fresh) return refuse(403, "REAUTHENTICATION_REQUIRED", "Confirm your identity.");
      return ok({ status: "OTP_SENT", channel: route.includes("email") ? "EMAIL" : "SMS", masked_target: "x***", expires_at: LATER }, 202);
    case "POST /auth/contacts/email/verify":
    case "POST /auth/contacts/mobile/verify":
      if (body.otp_code !== data.goodOtp) return refuse(401, "INVALID_OTP", "Invalid or expired code.");
      data.contacts = route.includes("email")
        ? { ...data.contacts, has_verified_email: true, masked_email: "n***@example.test" }
        : { ...data.contacts, has_verified_mobile: true, masked_mobile: "******5678" };
      return ok(data.contacts);
    case "POST /auth/reauthenticate/otp":
      return ok({ status: "OTP_REQUESTED", channel: body.channel, masked_destination: "t***", expires_at: LATER, resend_available_at: AT }, 202);
    case "POST /auth/reauthenticate":
      if (body.password === data.goodPassword || body.otp_code === data.goodOtp) {
        data.fresh = true;
        return ok(session(data));
      }
      return refuse(403, body.password ? "INVALID_CREDENTIALS" : "INVALID_OTP", "Not accepted.");
    case "POST /auth/password/change":
      if (!data.fresh) return refuse(403, "REAUTHENTICATION_REQUIRED", "Confirm your identity.");
      return body.current_password === data.goodPassword
        ? ok({ status: "password_changed" })
        : refuse(403, "INVALID_CREDENTIALS", "Wrong password.");
    case "GET /auth/sessions":
      return ok({ items: data.sessions, total: data.sessions.length });
    case "POST /auth/sessions/:id/revoke": {
      const found = data.sessions.find((item) => item.id === orgId);
      if (!found) return missing();
      found.status = "REVOKED";
      data.sessions = data.sessions.filter((item) => item !== found);
      if (found.is_current) data.persona = "signed_out";
      return ok({ id: found.id, status: "REVOKED", already_revoked: false });
    }
    case "GET /invitations/mine":
      if (signedOut) return unauthenticated();
      return ok({ items: data.myInvitations ?? [], total: (data.myInvitations ?? []).length });
    case "POST /invitations/:id/accept": {
      if (signedOut) return unauthenticated();
      const wanted = (data.myInvitations ?? []).find((item) => item.id === orgId);
      if (!wanted || wanted.state !== "AVAILABLE") {
        return refuse(403, "FORBIDDEN", "Invitation is invalid or unavailable.");
      }
      wanted.state = "ACCEPTED";
      return ok({
        organization_id: wanted.organization_id,
        membership_id: 1,
        role_assignment_id: 1,
        scope_type: wanted.scope_type,
        school_id: wanted.school_id,
        redirect_to: `/trusts/${wanted.organization_id}`,
      });
    }
    case "POST /invitations/check":
    case "POST /invitations/accept": {
      if (route.endsWith("accept") && signedOut) return unauthenticated();
      if (CLOSED_INVITATIONS[body.token]) {
        return refuse(409, CLOSED_INVITATIONS[body.token], "Invitation is no longer open.");
      }
      if (body.token !== "valid-token") return refuse(404, "NOT_FOUND", "Invitation not found.");
      if (route.endsWith("check")) {
        return ok({
          valid: true,
          organization_id: 9001,
          organization_name: "Saraswati Vidya Mandal",
          role_code: "OFFICE_CLERK",
          role_name: "Office Clerk",
          is_super_admin: false,
          scope_type: "TENANT",
          school_id: null,
          expires_at: LATER,
          masked_email: "n***@example.test",
        });
      }
      return ok({
        organization_id: 9001,
        membership_id: 4,
        role_assignment_id: 104,
        scope_type: "TENANT",
        school_id: null,
        redirect_to: "/trusts/9001",
      });
    }
    default:
      return null;
  }
}
const missing = () => ok({ code: "NOT_FOUND", message: "Record not found.", details: null }, 404);
const stale = () =>
  ok({ code: "CONFLICT", message: "The record was changed by someone else." }, 409);
const list = (items) => ok({ items, total: items.length });
const page = (items, query) => {
  const limit = Number(query.get("limit") ?? 20);
  const offset = Number(query.get("offset") ?? 0);
  return ok({ items: items.slice(offset, offset + limit), total: items.length, limit, offset });
};
const bump = (record, changes) => {
  Object.assign(record, changes, { row_version: record.row_version + 1 });
  return ok(record);
};

const LEGAL_CODES = [
  "PRIVACY_POLICY",
  "TERMS_OF_SERVICE",
  "COOKIE_POLICY",
  "DATA_COLLECTION_NOTICE",
  "DATA_RIGHTS_GRIEVANCE_POLICY",
  "SECURITY_PRIVACY_STATEMENT",
  "ACCEPTABLE_USE_POLICY",
];

/** A SYNTHETIC published edition of a legal document (summary shape of the public API). */
const legalVersion = (code, index) => ({
  id: 700 + index,
  document_code: code,
  version_label: "1.0-synthetic",
  language: "en",
  title: code.replaceAll("_", " "),
  content_sha256: "0".repeat(64),
  material_change: false,
  effective_from: AT,
  published_at: AT,
  supersedes_version_id: null,
});

/**
 * Legal routes (PLATFORM-ADMIN-UI-013): the public library and version history, which need
 * no sign-in, and the platform library, refused here as the real backend refuses an
 * operator without PLATFORM_LEGAL_EDITOR / PLATFORM_LEGAL_PUBLISHER. Null for anything else.
 */
function legalRoute(data, method, path) {
  if (method !== "GET") return null;
  if (path === "/legal/documents") {
    return ok({
      items: LEGAL_CODES.map((code, index) => ({
        document_code: code,
        current_versions: [legalVersion(code, index)],
      })),
    });
  }
  // GROUP-B-LEGAL-AND-UX-001: one current public edition, with SYNTHETIC text, for page review.
  const current = /^\/legal\/documents\/([A-Z_]+)$/.exec(path);
  if (current) {
    const index = LEGAL_CODES.indexOf(current[1]);
    if (index < 0) return refuse(404, "NOT_FOUND", "Not found.");
    const title = current[1].replaceAll("_", " ");
    return ok({
      ...legalVersion(current[1], index),
      content: `# ${title}\n\n> Demonstration edition — synthetic data only.\n\n## 1. Purpose\n\nThis SYNTHETIC text stands in for the published ${title} so the page layout can be reviewed.\n\n## 2. Scope\n\n- It applies to the VEENAKSHARA demonstration only.\n- It contains no real policy commitments.`,
    });
  }
  const versions = /^\/legal\/documents\/([A-Z_]+)\/versions$/.exec(path);
  if (versions) {
    const index = LEGAL_CODES.indexOf(versions[1]);
    return index < 0
      ? refuse(404, "NOT_FOUND", "Not found.")
      : ok({ document_code: versions[1], items: [legalVersion(versions[1], index)] });
  }
  return null;
}

/**
 * Platform operations reads (GROUP-C-PLATFORM-OPERATIONS-001), answered from the synthetic
 * fixtures above, with the backend's role checks: registry, metrics and operators for the
 * Platform Owner; audit events for Owner or Security; support grants for Owner, Support or
 * Security. PATCH /auth/me/profile changes only the signed-in persona's own name.
 */
function platformOpsRoute(data, method, path, query, body) {
  if (method === "PATCH" && path === "/auth/me/profile") {
    if (data.persona === "signed_out") return refuse(401, "UNAUTHENTICATED", "Authentication is required.");
    const first = String(body?.first_name ?? "").trim();
    const last = String(body?.last_name ?? "").trim();
    if (!first || !last) return refuse(422, "INVALID_INPUT", "Enter a valid name.");
    data.profileName = { first_name: first, last_name: last };
    return ok(meFor(data).user);
  }
  if (!/^\/platform\/(organizations|schools|metrics|operators|audit-events|support-grants)/.test(path)) return null;
  if (data.persona === "signed_out") return refuse(401, "UNAUTHENTICATED", "Authentication is required.");
  if (data.persona !== "owner") return refuse(403, "FORBIDDEN", "Platform authority is required.");
  if (method !== "GET") return refuse(405, "METHOD_NOT_ALLOWED", "Method not allowed.");
  const limit = Number(query.get("limit") ?? 20);
  const offset = Number(query.get("offset") ?? 0);
  const search = (query.get("search") ?? "").toLowerCase();
  const status = query.get("status") ?? "";
  const counts = (items) => ({
    ACTIVE: items.filter((i) => i.status === "ACTIVE").length,
    INACTIVE: items.filter((i) => i.status === "INACTIVE").length,
  });
  const schoolsOf = (orgId) => data.schools.filter((s) => s.organization_id === orgId);
  const registryOrg = (o) => ({
    id: o.id, legal_name: o.legal_name, display_name: o.display_name, organization_type: o.organization_type,
    status: o.status, onboarding_status: o.onboarding_status, created_at: o.created_at, updated_at: o.updated_at,
    row_version: o.row_version, school_count: schoolsOf(o.id).length,
  });
  const registrySchool = (s) => {
    const o = data.organizations.find((x) => x.id === s.organization_id);
    return {
      id: s.id, school_code: s.school_code, legal_name: s.legal_name, display_name: s.display_name, status: s.status,
      organization_type: o.organization_type, created_at: s.created_at, updated_at: s.updated_at, row_version: s.row_version,
      organization: { id: o.id, display_name: o.display_name, organization_type: o.organization_type, status: o.status },
    };
  };
  if (path === "/platform/organizations") {
    const matched = data.organizations.filter((o) => !search || o.display_name.toLowerCase().includes(search) || o.legal_name.toLowerCase().includes(search));
    const filtered = matched.filter((o) => !status || o.status === status);
    return ok({
      items: filtered.slice(offset, offset + limit).map(registryOrg), total: filtered.length, limit, offset,
      status_counts: counts(matched), onboarding_pending: matched.filter((o) => o.onboarding_status === "PENDING").length,
    });
  }
  const org = /^\/platform\/organizations\/(\d+)$/.exec(path);
  if (org) {
    const o = data.organizations.find((x) => x.id === Number(org[1]));
    if (!o) return refuse(404, "NOT_FOUND", "Not found.");
    return ok({
      ...registryOrg(o), timezone: o.timezone, contact_email: o.contact_email, contact_phone: o.contact_phone,
      contact_address: o.contact_address, administrator_state: "APPOINTED",
      schools: schoolsOf(o.id).map(({ id, school_code, display_name, status: st }) => ({ id, school_code, display_name, status: st })),
    });
  }
  if (path === "/platform/schools") {
    const matched = data.schools.filter((s) => !search || s.display_name.toLowerCase().includes(search) || s.school_code.toLowerCase().includes(search));
    const filtered = matched.filter((s) => !status || s.status === status);
    return ok({ items: filtered.slice(offset, offset + limit).map(registrySchool), total: filtered.length, limit, offset, status_counts: counts(matched) });
  }
  const school = /^\/platform\/schools\/(\d+)$/.exec(path);
  if (school) {
    const s = data.schools.find((x) => x.id === Number(school[1]));
    if (!s) return refuse(404, "NOT_FOUND", "Not found.");
    return ok({ ...registrySchool(s), contact_email: s.contact_email, contact_phone: s.contact_phone, contact_address: s.contact_address });
  }
  const me = meFor(data).user;
  if (path === "/platform/metrics") {
    return ok({
      registered_trusts: data.organizations.filter((o) => o.organization_type === "TRUST").length,
      standalone_school_organizations: data.organizations.filter((o) => o.organization_type !== "TRUST").length,
      registered_organizations: data.organizations.length, registered_schools: data.schools.length,
      active_operators: 1, pending_actions: 0, pending_onboarding: 0, pending_operator_activation: 0,
      pending_actions_definition: "Organizations whose onboarding is PENDING, plus active platform operators whose credentials or login-email verification are still outstanding.",
    });
  }
  if (path === "/platform/operators") {
    return ok({
      items: [
        { user_id: me.id, first_name: me.first_name, last_name: me.last_name, username: "synthetic.owner", operator_status: "ACTIVE", account_status: "ACTIVE", roles: ["PLATFORM_OWNER"], is_owner: true, activation_state: "ACTIVE", created_at: AT },
        { user_id: 950, first_name: null, last_name: null, username: null, operator_status: "ACTIVE", account_status: "ACTIVE", roles: ["PLATFORM_SECURITY"], is_owner: false, activation_state: "PENDING_CREDENTIALS", created_at: AT },
      ],
      total: 2, active: 1, pending: 1, inactive: 0,
    });
  }
  const events = [
    { id: 2, occurred_at: AT, action_code: "organization.deactivated", category: "ORGANIZATIONS", outcome: "SUCCESS", subject_kind: "organization", subject_id: 9002, organization_id: 9002, correlation_id: "corr-2", actor: { type: "PLATFORM_OPERATOR", user_id: me.id, username: "synthetic.owner", first_name: me.first_name, last_name: me.last_name } },
    { id: 1, occurred_at: AT, action_code: "auth_session.created", category: "AUTHENTICATION", outcome: "SUCCESS", subject_kind: "auth_session", subject_id: 1, organization_id: null, correlation_id: "corr-1", actor: { type: "USER", user_id: me.id, username: "synthetic.owner", first_name: me.first_name, last_name: me.last_name } },
  ];
  if (path === "/platform/audit-events/summary") return ok({ audit_events: events.length, security_events: 1, operator_changes: 0 });
  if (path === "/platform/audit-events") {
    const category = query.get("category") ?? "";
    const filtered = events.filter((e) => (!category || e.category === category) && (!search || e.action_code.includes(search)));
    return ok({ items: filtered.slice(offset, offset + limit), total: filtered.length, limit, offset });
  }
  const event = /^\/platform\/audit-events\/(\d+)$/.exec(path);
  if (event) {
    const e = events.find((x) => x.id === Number(event[1]));
    return e ? ok({ ...e, changes: { status: { from: "ACTIVE", to: "INACTIVE" }, reason: "Synthetic reason", password: "[redacted]" } }) : refuse(404, "NOT_FOUND", "Not found.");
  }
  if (path === "/platform/support-grants") return ok({ items: [], counts: { SCHEDULED: 0, ACTIVE: 0, EXPIRED: 0, REVOKED: 0 }, scope: "ALL" });
  return refuse(404, "NOT_FOUND", "Not found.");
}

/**
 * Platform legal administration (GROUP-B-LEGAL-AND-UX-001). As on the real backend, an active
 * PLATFORM_OWNER (the `owner` persona) reads the library and drafts, discards and publishes;
 * every other persona is refused. Versions live in memory, start from the synthetic
 * published editions, and published ones are never changed.
 */
function legalAdminRoute(data, method, path, body) {
  if (!path.startsWith("/platform/legal/")) return null;
  if (data.persona === "signed_out") return refuse(401, "UNAUTHENTICATED", "Authentication is required.");
  if (data.persona !== "owner") return refuse(403, "FORBIDDEN", "Platform authority is required.");
  data.legalVersions ??= LEGAL_CODES.map((code, index) => ({
    ...legalVersion(code, index),
    audience: "PUBLIC",
    status: "PUBLISHED",
    published_by_user_id: 900,
    created_by_user_id: 900,
    created_at: AT,
    row_version: 1,
    content: `# ${code.replaceAll("_", " ")}\n\nSynthetic published text.`,
  }));
  const all = data.legalVersions;
  const summary = ({ content, ...rest }) => (void content, rest);
  if (method === "GET" && path === "/platform/legal/documents") {
    return ok({
      items: LEGAL_CODES.map((code) => ({
        document_code: code,
        audience: "PUBLIC",
        versions: all.filter((v) => v.document_code === code).map(summary),
      })),
    });
  }
  const one = /^\/platform\/legal\/versions\/(\d+)(\/(publish|discard))?$/.exec(path);
  if (one) {
    const version = all.find((v) => v.id === Number(one[1]));
    if (!version) return refuse(404, "NOT_FOUND", "Legal document version not found.");
    if (method === "GET" && !one[2]) return ok(version);
    if (method === "POST" && one[2]) {
      if (body?.expected_row_version !== version.row_version) {
        return refuse(409, "CONFLICT", "The version was changed by someone else; reload it.");
      }
      if (version.status !== "DRAFT") {
        return refuse(409, "CONFLICT", "Only a draft can be changed; a published version is immutable.");
      }
      if (one[3] === "discard") return bump(version, { status: "DISCARDED" });
      const previous = all.find(
        (v) => v.document_code === version.document_code && v.status === "PUBLISHED",
      );
      return bump(version, {
        status: "PUBLISHED",
        published_at: new Date().toISOString(),
        effective_from: new Date().toISOString(),
        published_by_user_id: 900,
        supersedes_version_id: previous?.id ?? null,
      });
    }
  }
  const create = /^\/platform\/legal\/documents\/([A-Z_]+)\/versions$/.exec(path);
  if (create && method === "POST") {
    if (!LEGAL_CODES.includes(create[1])) return refuse(404, "NOT_FOUND", "Legal document not found.");
    if (/<[a-z!/]/i.test(body?.content ?? "")) return refuse(422, "VALIDATION_ERROR", "HTML is not allowed.");
    const taken = all.some(
      (v) => v.document_code === create[1] && v.version_label === body.version_label && v.status !== "DISCARDED",
    );
    if (taken) return refuse(409, "CONFLICT", "This version label is already used for the document and language.");
    const version = {
      id: 800 + all.length,
      document_code: create[1],
      audience: "PUBLIC",
      version_label: body.version_label,
      language: body.language,
      title: body.title,
      content: body.content,
      content_sha256: "1".repeat(64),
      material_change: Boolean(body.material_change),
      status: "DRAFT",
      effective_from: null,
      published_at: null,
      published_by_user_id: null,
      supersedes_version_id: null,
      created_by_user_id: 900,
      created_at: new Date().toISOString(),
      row_version: 1,
    };
    all.push(version);
    return ok(version, 201);
  }
  return null;
}

export function handle(data, method, url, body, headers) {
  // Node lower-cases header names; the browser client sends them capitalised.
  if (headers) {
    headers = Object.fromEntries(
      Object.entries(headers).flatMap(([name, value]) => [
        [name, value],
        [name.replace(/(^|-)([a-z])/g, (_, dash, letter) => dash + letter.toUpperCase()), value],
      ]),
    );
  }
  const { pathname, searchParams: query } = new URL(url, "http://mock.test");
  const path = pathname.replace(/^.*\/api\/v1/, "");
  const route = `${method} ${path.replace(/\/\d+(?=\/|$)/g, "/:id")}`;
  const ids = [...path.matchAll(/\/(\d+)(?=\/|$)/g)].map((match) => Number(match[1]));
  const [orgId, id] = ids;
  // As on the server: a signed-in browser's changes need the current CSRF token.
  const PUBLIC_POST = /^POST \/(auth\/(login\/(username|password|email|mobile)|register|password\/(forgot|reset))|auth\/login)/;
  if (method !== "GET" && headers && PUBLIC_POST.test(route) && route !== "POST /auth/username-availability") {
    const sent = headers["X-CSRF-Token"] ?? headers["x-csrf-token"];
    if (sent !== data.loginCsrf) return refuse(403, "CSRF_INVALID", "Invalid or missing CSRF token.");
  } else if (
    method !== "GET" &&
    headers &&
    data.persona !== "signed_out" &&
    route !== "POST /auth/username-availability"
  ) {
    const sent = headers["X-CSRF-Token"] ?? headers["x-csrf-token"];
    if (sent !== data.csrf) return refuse(403, "CSRF_INVALID", "Invalid or missing CSRF token.");
  }
  const auth = authRoute(data, route, body, orgId);
  if (auth) return auth;
  const legal =
    legalRoute(data, method, path) ?? legalAdminRoute(data, method, path, body) ?? platformOpsRoute(data, method, path, query, body);
  if (legal) return legal;
  if (data.persona === "signed_out") {
    return refuse(401, "UNAUTHENTICATED", "Authentication is required.");
  }
  const trust = data.organizations.find((item) => item.id === orgId);
  const mine = (items) => items.filter((item) => item.organization_id === orgId);
  const find = (items, key = "id") => mine(items).find((item) => item[key] === id);
  const superAdmins = () =>
    mine(data.assignments)
      .filter((item) => data.roles.find((role) => role.id === item.role_id)?.is_system_role)
      .map((item) => {
        const member = data.members.find((m) => m.membership_id === item.membership_id);
        return {
          assignment_id: item.id,
          organization_id: orgId,
          membership_id: item.membership_id,
          user_id: member.user_id,
          login_email: member.login_email,
          assignment_status: item.status,
          membership_status: member.membership_status,
          account_status: member.account_status,
          starts_at: item.starts_at,
          ends_at: item.ends_at,
          created_at: item.created_at,
          row_version: item.row_version,
        };
      });
  const invite = (items, roleId) => {
    const created = {
      id: 900 + items.length,
      organization_id: orgId,
      invited_email: body.invited_email,
      role_id: roleId,
      scope_type: body.scope_type ?? "TENANT",
      status: "PENDING",
      expires_at: body.expires_at,
      accepted_at: null,
      revoked_at: null,
      created_at: AT,
    };
    items.push(created);
    return ok(created, 201);
  };
  const withdraw = (items) => {
    const found = find(items);
    if (!found) return missing();
    found.status = "REVOKED";
    return ok(found);
  };

  switch (route) {
    case "GET /organizations":
      return page(data.organizations, query);
    case "POST /organizations": {
      const created = {
        ...data.organizations[1],
        ...body,
        id: 9000 + data.organizations.length + 1,
        row_version: 1,
      };
      data.organizations.push(created);
      return ok(created, 201);
    }
    case "GET /organizations/:id":
      return trust ? ok(trust) : missing();
    case "PATCH /organizations/:id": {
      const { expected_row_version, ...changes } = body;
      return expected_row_version === trust.row_version ? bump(trust, changes) : stale();
    }
    case "POST /organizations/:id/deactivate":
      return trust ? bump(trust, { status: "INACTIVE" }) : missing();
    case "POST /organizations/:id/activate":
      return trust ? bump(trust, { status: "ACTIVE" }) : missing();
    case "GET /organizations/:id/super-admins":
      return list(superAdmins());
    case "POST /organizations/:id/super-admins/first":
      return ok(
        {
          id: 950,
          organization_id: orgId,
          invited_email: body.login_email,
          role_id: 1,
          scope_type: "TENANT",
          status: "PENDING",
          expires_at: LATER,
          accepted_at: null,
          revoked_at: null,
          created_at: AT,
        },
        201,
      );
    case "GET /organizations/:id/super-admins/invitations":
      return list(mine(data.adminInvitations));
    case "POST /organizations/:id/super-admins/invitations":
      return invite(data.adminInvitations, 10);
    case "POST /organizations/:id/super-admins/invitations/:id/revoke":
      return withdraw(data.adminInvitations);
    case "POST /organizations/:id/super-admins/:id/revoke": {
      const found = find(data.assignments);
      const row = superAdmins().find((item) => item.assignment_id === id);
      found.status = "REVOKED";
      return ok({ ...row, assignment_status: "REVOKED" });
    }
    case "GET /organizations/:id/members":
      return page(mine(data.members), query);
    case "GET /organizations/:id/members/invitations":
      return list(mine(data.memberInvitations));
    case "POST /organizations/:id/members/invitations":
      return invite(data.memberInvitations, body.role_id);
    case "POST /organizations/:id/members/invitations/:id/revoke":
      return withdraw(data.memberInvitations);
    case "GET /organizations/:id/members/:id": {
      const found = find(data.members, "membership_id");
      return found ? ok(found) : missing();
    }
    case "POST /organizations/:id/members/:id/revoke":
      return bump(find(data.members, "membership_id"), {
        membership_status: "REVOKED",
        revoked_at: AT,
      });
    case "GET /organizations/:id/permissions":
      return list(data.permissions);
    case "GET /organizations/:id/roles":
      return page(mine(data.roles), query);
    case "GET /organizations/:id/roles/:id": {
      const found = find(data.roles);
      return found ? ok(found) : missing();
    }
    case "POST /organizations/:id/roles": {
      const created = { ...data.roles[1], ...body, id: 10 + data.roles.length, row_version: 1 };
      data.roles.push(created);
      return ok(created, 201);
    }
    case "PATCH /organizations/:id/roles/:id": {
      const { expected_row_version, ...changes } = body;
      const found = find(data.roles);
      return expected_row_version === found.row_version ? bump(found, changes) : stale();
    }
    case "GET /organizations/:id/role-templates":
      return list([
        {
          template_code: "SCHOOL_PRINCIPAL",
          display_name: "School Principal",
          description: "Default school leader template",
          scope_type: "SCHOOL",
          version: 1,
          status: "ACTIVE",
          is_product_template: true,
          permissions: ["organization.view", "membership.view"],
        },
      ]);
    case "POST /organizations/:id/role-templates/:id/copy": {
      const created = {
        ...data.roles[1],
        id: 10 + data.roles.length,
        role_code: body.role_code,
        display_name: body.display_name,
        description: body.description ?? null,
        scope_type: body.scope_type ?? "SCHOOL",
        school_id: body.school_id ?? null,
        template_code: "SCHOOL_PRINCIPAL",
        source_template_version: 1,
        permissions: ["organization.view", "membership.view"],
        row_version: 1,
      };
      data.roles.push(created);
      return ok(created, 201);
    }
    case "POST /organizations/:id/roles/:id/copy": {
      const found = find(data.roles);
      if (!found) return missing();
      const created = {
        ...found,
        id: 10 + data.roles.length,
        role_code: body.role_code,
        display_name: body.display_name,
        description: body.description ?? found.description ?? null,
        scope_type: body.scope_type ?? found.scope_type ?? "TENANT",
        school_id: body.school_id ?? null,
        source_role_id: found.id,
        row_version: 1,
      };
      data.roles.push(created);
      return ok(created, 201);
    }
    case "POST /organizations/:id/roles/:id/impact-preview": {
      const found = find(data.roles);
      if (!found) return missing();
      const next = new Set(body.permissions ?? found.permissions);
      const curr = new Set(found.permissions);
      const added = [...next].filter((p) => !curr.has(p)).sort();
      const removed = [...curr].filter((p) => !next.has(p)).sort();
      return ok({
        role_id: found.id,
        role_code: found.role_code,
        current_row_version: found.row_version,
        current_status: found.status,
        proposed_status: body.status ?? found.status,
        current_permissions: found.permissions,
        added_permissions: added,
        removed_permissions: removed,
        affected_assignment_count: data.assignments.filter((a) => a.role_id === found.id && a.status === "ACTIVE").length,
        affected_school_ids: [],
        has_tenant_assignments: true,
        has_governing_principal_assignment: false,
        prohibited_or_protected_issues: [],
        can_apply: true,
      });
    }
    case "GET /organizations/:id/sod-rules":
      return list(data.sodRules ?? []);
    case "GET /organizations/:id/authorization-audit":
      return ok({
        items: [
          {
            id: 1,
            occurred_at: AT,
            actor_user_id: 501,
            action_code: "role.permissions_updated",
            outcome: "SUCCESS",
            school_id: null,
            subject_type: "role",
            subject_id: Number(query.get("role_id")),
            changes_json: { permissions: { from: [], to: ["membership.view"] } },
          },
        ],
        total: 1,
      });
    case "GET /organizations/:id/module-entitlements":
      return list([
        {
          module_code: "STUDENT_MANAGEMENT",
          display_name: "Student Management",
          is_mandatory: false,
          commercial_package_code: "STD",
          state: "ACTIVE",
          read_allowed: true,
          write_allowed: true,
          read_only: false,
        },
      ]);
    case "GET /organizations/:id/role-assignments": {
      const member = Number(query.get("membership_id"));
      const role = Number(query.get("role_id"));
      return page(
        mine(data.assignments).filter(
          (item) => (!member || item.membership_id === member) && (!role || item.role_id === role),
        ),
        query,
      );
    }
    case "POST /organizations/:id/role-assignments": {
      const created = {
        ...data.assignments[1],
        ...body,
        id: 100 + data.assignments.length,
        row_version: 1,
      };
      data.assignments.push(created);
      return ok(created, 201);
    }
    case "POST /organizations/:id/role-assignments/:id/revoke":
      return bump(find(data.assignments), { status: "REVOKED" });
    case "POST /organizations/standalone-school": {
      if (data.persona !== "owner") return refuse(403, "FORBIDDEN", "Not permitted.");
      const key = headers?.["Idempotency-Key"];
      if (!key) return refuse(422, "VALIDATION_ERROR", "Idempotency-Key is required.");
      data.onboarding ??= new Map();
      const prior = data.onboarding.get(key);
      if (prior) {
        return prior.school.school_code === body.school_code
          ? ok(prior.result, 201)
          : refuse(409, "CONFLICT", "Idempotency-Key was already used with different details.");
      }
      const organization = {
        ...data.organizations[1],
        ...body,
        id: 9100 + data.organizations.length,
        organization_type: "STANDALONE_SCHOOL",
        onboarding_status: data.interruptOnboarding ? "PENDING" : "COMPLETE",
        status: data.interruptOnboarding ? "INACTIVE" : "ACTIVE",
        row_version: 1,
      };
      const school = { ...data.schools[0], id: 400 + data.schools.length, organization_id: organization.id, ...body };
      const result = { organization, school };
      data.onboardingCalls = (data.onboardingCalls ?? 0) + 1;
      if (data.interruptOnboarding) {
        // The first attempt stops half-way; the same key finishes it.
        data.interruptOnboarding = false;
        data.onboarding.set(key, { school, result: { organization: { ...organization, onboarding_status: "COMPLETE", status: "ACTIVE" }, school } });
        data.organizations.push({ ...organization, onboarding_status: "COMPLETE", status: "ACTIVE" });
        return ok(result, 201);
      }
      data.onboarding.set(key, { school, result });
      data.organizations.push(organization);
      return ok(result, 201);
    }
    case "GET /organizations/:id/schools": {
      if (trust?.organization_type === "STANDALONE_SCHOOL") return page(data.schools.slice(0, 1), query);
      return page(data.schools.filter((item) => item.organization_id === orgId), query);
    }
    case "GET /organizations/:id/schools/:id": {
      const found = data.schools.find((item) => item.id === id);
      return found ? ok(found) : missing();
    }
    case "POST /organizations/:id/schools": {
      if (trust?.organization_type === "STANDALONE_SCHOOL") return refuse(409, "CONFLICT", "A standalone school has one school.");
      if (data.schools.some((item) => item.organization_id === orgId && item.school_code === body.school_code)) {
        return refuse(409, "CONFLICT", "A record with the same code exists.");
      }
      const created = { ...data.schools[0], ...body, id: 300 + data.schools.length + 1, organization_id: orgId, row_version: 1 };
      data.schools.push(created);
      return ok(created, 201);
    }
    case "GET /organizations/:id/support-grants":
      return list(mine(data.grants));
    case "POST /organizations/:id/support-grants": {
      const key = headers?.["Idempotency-Key"];
      if (!key) return refuse(422, "VALIDATION_ERROR", "Idempotency-Key is required.");
      data.grantKeys ??= new Map();
      const prior = data.grantKeys.get(key);
      if (prior) {
        return JSON.stringify(prior.body) === JSON.stringify(body)
          ? ok(prior.grant, 201)
          : refuse(409, "CONFLICT", "Idempotency-Key was already used for a different support grant.");
      }
      const grant = {
        id: 500 + data.grants.length, organization_id: orgId, scope_type: body.scope_type, school_id: body.school_id,
        operator_id: body.operator_user_id, authorized_by_membership_id: 1, reason: body.reason, actions: body.actions,
        status: "ACTIVE", starts_at: AT, expires_at: body.expires_at, revoked_at: null, revoked_by_membership_id: null,
        renews_grant_id: null, correlation_id: "c-1", created_at: AT, row_version: 1,
      };
      data.grants.push(grant);
      data.grantKeys.set(key, { body, grant });
      return ok(grant, 201);
    }
    case "POST /organizations/:id/support-grants/:id/revoke": {
      const found = data.grants.find((item) => item.id === id);
      return found ? bump(found, { status: "REVOKED", revoked_at: AT }) : missing();
    }
    case "GET /organizations/:id/approvals/types":
      return list(data.approvalTypes);
    case "GET /organizations/:id/approvals": {
      const wanted = query.get("status");
      return page(mine(data.approvals).filter((item) => !wanted || item.status === wanted), query);
    }
    case "POST /organizations/:id/approvals":
      return refuse(422, "VALIDATION_ERROR", "No approved approval policy.");
    case "GET /organizations/:id/approvals/:id": {
      const found = find(data.approvals);
      return found ? ok({ request: found, history: found.history ?? [] }) : missing();
    }
    case "POST /organizations/:id/approvals/:id/approve":
    case "POST /organizations/:id/approvals/:id/reject":
    case "POST /organizations/:id/approvals/:id/cancel": {
      const found = find(data.approvals);
      if (!found) return missing();
      if (found.status !== "PENDING") return refuse(409, "CONFLICT", "The request is no longer pending.");
      const to = { approve: "APPROVED", reject: "REJECTED", cancel: "CANCELLED" }[route.split("/").at(-1)];
      return bump(found, { status: to, decision_remarks: body.remarks });
    }
    default:
      return missing();
  }
}
