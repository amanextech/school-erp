/**
 * SYNTHETIC test double of the Trust API. Test-only: nothing under src/ imports it.
 * It copies response shapes, not authorization or business rules, so passing against
 * it says nothing about the real backend or MariaDB.
 */

const AT = "2026-12-01T09:00:00";

export function createData() {
  const organization = (id, display_name, extra = {}) => ({
    id,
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
    sessionId: 7001,
    csrf: "csrf-synthetic-1",
    loginConfigured: false,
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
  mfa_verified: true,
  redirect_to: null,
});

/** The /auth/me answer for the current synthetic persona. */
export function meFor(data) {
  const [userId, email, membershipId, permissions] = {
    superadmin: [501, "trustee@example.test", 1, ALL_PERMISSIONS],
    viewer: [502, "clerk@example.test", 2, VIEW_ONLY],
    owner: [900, "owner@platform.example.test", null, []],
  }[data.persona];
  const operator = data.persona === "owner";
  return {
    user: {
      id: userId,
      login_email: email,
      email_verified: data.invitationEmailVerified,
      account_status: "ACTIVE",
    },
    session: session(data),
    is_platform_operator: operator,
    platform_roles: operator ? ["PLATFORM_OWNER"] : [],
    memberships: operator
      ? []
      : data.organizations.map((trust) => ({
          organization_id: trust.id,
          legal_name: trust.legal_name,
          display_name: trust.display_name,
          organization_status: trust.status,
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
function authRoute(data, route, body) {
  const signedOut = data.persona === "signed_out";
  const unauthenticated = () => refuse(401, "UNAUTHENTICATED", "Authentication is required.");
  switch (route) {
    case "GET /auth/login":
      return data.loginConfigured
        ? ok({}, 302)
        : refuse(503, "IDP_NOT_CONFIGURED", "External identity provider is not configured.");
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

export function handle(data, method, url, body, headers) {
  const { pathname, searchParams: query } = new URL(url, "http://mock.test");
  const path = pathname.replace(/^.*\/api\/v1/, "");
  const route = `${method} ${path.replace(/\/\d+(?=\/|$)/g, "/:id")}`;
  const ids = [...path.matchAll(/\/(\d+)(?=\/|$)/g)].map((match) => Number(match[1]));
  const [orgId, id] = ids;
  // As on the server: a signed-in browser's changes need the current CSRF token.
  if (method !== "GET" && headers && data.persona !== "signed_out") {
    const sent = headers["X-CSRF-Token"] ?? headers["x-csrf-token"];
    if (sent !== data.csrf) return refuse(403, "CSRF_INVALID", "Invalid or missing CSRF token.");
  }
  const auth = authRoute(data, route, body);
  if (auth) return auth;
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
      return ok({ ...superAdmins()[0], login_email: body.login_email }, 201);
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
    case "GET /organizations/:id/role-assignments": {
      const member = Number(query.get("membership_id"));
      return page(
        mine(data.assignments).filter((item) => !member || item.membership_id === member),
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
    default:
      return missing();
  }
}
