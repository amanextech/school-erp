/**
 * Every client call must match the backend's OpenAPI document. `openapi.json` is a
 * snapshot of `app.openapi()`; regenerate it from backend/ when the API changes:
 *   uv run --frozen python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=1, sort_keys=True))" > ../web/tests/contract/openapi.json
 */
import { describe, expect, it } from "vitest";

import * as auth from "@/lib/api/auth";
import * as api from "@/lib/api/organizations";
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
  ["checkInvitation", () => auth.checkInvitation("valid-token")],
  ["acceptInvitation", () => auth.acceptInvitation("valid-token")],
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
  ["getRole", () => api.getRole(9001, 11)],
  ["createRole", () => api.createRole(9001, { role_code: "A", display_name: "A", permissions: [] })],
  ["updateRole", () => api.updateRole(9001, 11, { expected_row_version: 2, status: "INACTIVE" })],
  ["listRoleAssignments", () => api.listRoleAssignments(9001, { membershipId: 2 })],
  [
    "assignRole",
    () => api.assignRole(9001, { membership_id: 2, role_id: 12, ...scope, ends_at: null }),
  ],
  ["revokeRoleAssignment", () => api.revokeRoleAssignment(9001, 101, 4)],
];

/** The published operation a request resolves to; literal segments beat parameters. */
function operationFor(method: string, path: string) {
  const clean = `/api/v1${path.split("?")[0]}`;
  const template = Object.keys(paths).find(
    (candidate) =>
      paths[candidate][method.toLowerCase()] &&
      new RegExp(`^${candidate.replace(/\{[^}]+\}/g, "\\d+")}$`).test(clean),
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
    for (const [name, call] of CALLS) if (name !== "logout") await call();
    await auth.loginAvailability();
    await auth.logout();
    const used = new Set(mock.calls.map((c) => operationFor(c.method, c.path)));
    const unused = Object.entries(paths)
      // The callback belongs to the identity provider integration, not yet chosen.
      .filter(([path]) => /^\/api\/v1\/(organizations|invitations|auth(?!\/callback))/.test(path))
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
