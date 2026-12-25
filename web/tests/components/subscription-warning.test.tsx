/**
 * RBAC-025: the invitation and role-assignment dialogs warn about the subscription of the School actually
 * chosen, as the server reports it (RBAC-FE-FINAL-CLOSURE-001). The warning informs only.
 */
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";

import { AssignRoleDialog, InviteDialog } from "@/components/trusts/access-forms";
import type { Member, Permission, Role } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { mockApi } from "../support/harness";
import { meFor } from "../support/mock-api.mjs";

const SUBSCRIBED = 301;
const UNSUBSCRIBED = 302;
const WARNING = /Module not available in this subscription/;
const HELD = ["role.assign", "role.view", "school.view", "student.view"];

const permissions = [
  { code: "student.view", module_code: "STUDENT_MANAGEMENT", school_applicable: true },
] as Permission[];
const roles = [
  { id: 41, display_name: "Student Viewer", permissions: ["student.view"], is_system_role: false, status: "ACTIVE" },
] as Role[];
const members = [
  { membership_id: 2, login_email: "clerk@example.test", membership_status: "ACTIVE", account_status: "ACTIVE" },
] as Member[];

/**
 * A signed-in user with authority over the whole Trust or only at the two Schools, and a server that reports
 * the module for one School alone: neither the other School nor the Trust as a whole has it.
 */
function arrange(authority: "trust" | "schools") {
  const api = mockApi();
  api.data.schools.push({ ...api.data.schools[0], id: UNSUBSCRIBED, school_code: "S2", display_name: "School Two" });
  const asked: string[] = [];
  const serve = globalThis.fetch;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (!url.includes("/module-entitlements")) return serve(url, init);
    asked.push(url);
    const active = url.includes(`school_id=${SUBSCRIBED}`);
    const item = {
      module_code: "STUDENT_MANAGEMENT",
      display_name: "Student Management",
      state: active ? "ACTIVE" : "NEVER_ENTITLED",
      read_allowed: active,
      write_allowed: active,
    };
    return new Response(JSON.stringify({ items: [item], total: 1 }), { status: 200 });
  });

  const me = meFor(api.data);
  me.memberships[0].tenant_permissions = authority === "trust" ? HELD : [];
  me.memberships[0].school_permissions =
    authority === "trust" ? {} : { [SUBSCRIBED]: HELD, [UNSUBSCRIBED]: HELD };
  const show = (ui: ReactElement) =>
    render(
      <SessionContext.Provider
        value={{
          status: { state: "ready", me },
          retry: () => {},
          signOut: async () => ({ ok: true, data: { status: "signed_out" } }),
        }}
      >
        {ui}
      </SessionContext.Provider>,
    );
  return { api, asked, show, organizationId: me.memberships[0].organization_id };
}

/** Lets the entitlement answer reach the screen, so that an absent warning means something. */
const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 30)));

async function chooseSchool(asked: string[], id: number) {
  await screen.findByRole("option", { name: "School Two" });
  await userEvent.selectOptions(screen.getByLabelText("School"), String(id));
  await vi.waitFor(() => expect(asked.some((url) => url.includes(`school_id=${id}`))).toBe(true), 2000);
  await settle();
}

const none = () => {};
const DIALOGS: [string, (organizationId: number, schoolId?: number) => ReactElement][] = [
  [
    "invitation",
    (organizationId, schoolId) => (
      <InviteDialog
        organizationId={organizationId}
        schoolId={schoolId}
        staff={{ roles, permissions }}
        onDone={none}
        onClose={none}
      />
    ),
  ],
  [
    "role assignment",
    (organizationId, schoolId) => (
      <AssignRoleDialog
        organizationId={organizationId}
        schoolId={schoolId}
        members={members}
        fixed
        roles={roles}
        permissions={permissions}
        onDone={none}
        onClose={none}
      />
    ),
  ],
];

describe.each(DIALOGS)("subscription warning in the %s dialog", (_name, dialog) => {
  const chooseRole = () => userEvent.selectOptions(screen.getByLabelText("Role"), "41");

  it("follows the chosen School for someone who may give roles only at certain Schools", async () => {
    const { asked, show, organizationId } = arrange("schools");
    show(dialog(organizationId));
    await chooseRole();
    await settle();
    expect(screen.queryByText(WARNING), "no School chosen yet").toBeNull();

    await chooseSchool(asked, SUBSCRIBED);
    expect(screen.queryByText(WARNING)).toBeNull();
    await chooseSchool(asked, UNSUBSCRIBED);
    expect(screen.getByText(WARNING)).toBeTruthy();
  });

  it("follows Whole Trust or the chosen School for someone with Trust-wide authority", async () => {
    const { asked, show, organizationId } = arrange("trust");
    show(dialog(organizationId));
    await chooseRole();
    expect(await screen.findByText(WARNING), "Whole Trust").toBeTruthy();

    await userEvent.selectOptions(screen.getByLabelText("Applies to"), "SCHOOL");
    await settle();
    expect(screen.queryByText(WARNING), "no School chosen yet").toBeNull();
    await chooseSchool(asked, SUBSCRIBED);
    expect(screen.queryByText(WARNING)).toBeNull();
    await chooseSchool(asked, UNSUBSCRIBED);
    expect(screen.getByText(WARNING)).toBeTruthy();
  });

  it("uses the School it was opened for", async () => {
    const { show, organizationId } = arrange("trust");
    show(dialog(organizationId, UNSUBSCRIBED));
    await chooseRole();
    expect(await screen.findByText(WARNING)).toBeTruthy();
  });
});
