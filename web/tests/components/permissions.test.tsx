import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { Assignments } from "@/components/trusts/assignments";
import { RequirePermission } from "@/components/trusts/require";
import { RoleDetail } from "@/components/trusts/roles";
import { Staff } from "@/components/trusts/staff";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { mockApi } from "../support/harness";
import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

/** A member of the Trust with exactly these permissions. */
function renderAs(ui: ReactNode, tenant: string[], schools: Record<string, string[]> = {}) {
  const data = createData();
  data.persona = "viewer";
  const me = meFor(data);
  me.memberships[0].tenant_permissions = tenant;
  me.memberships[0].school_permissions = schools;
  const trust = data.organizations[0] as Organization;
  return render(
    <SessionContext.Provider
      value={{ status: { state: "ready", me }, retry: () => {}, signOut: vi.fn() }}
    >
      <TrustProvider value={{ trust, reload: async () => {} }}>{ui}</TrustProvider>
    </SessionContext.Provider>,
  );
}
const VIEW = ["organization.view", "membership.view", "role.view"];
const options = (select: HTMLElement) =>
  within(select)
    .getAllByRole("option")
    .map((option) => option.textContent);

describe("Actions follow effective permissions", () => {
  it("opens a school-scoped screen for a permission held at one school only", () => {
    mockApi();
    renderAs(
      <>
        <RequirePermission codes={["school.view"]} anySchool>
          school list
        </RequirePermission>
        <RequirePermission codes={["school.view"]}>trust-wide only</RequirePermission>
      </>,
      ["organization.view"],
      { "7": ["school.view"] },
    );
    expect(screen.getByText("school list")).toBeTruthy();
    expect(screen.queryByText("trust-wide only")).toBeNull();
    expect(screen.getByText("Not available to your account")).toBeTruthy();
  });

  it("keeps a school-scoped screen closed without the permission anywhere", () => {
    mockApi();
    renderAs(
      <RequirePermission codes={["school.view"]} anySchool>
        school list
      </RequirePermission>,
      ["organization.view"],
      { "7": ["campus.view"] },
    );
    expect(screen.queryByText("school list")).toBeNull();
  });

  it("lets a school-level assigner give school roles for their own school only", async () => {
    const api = mockApi();
    renderAs(<Assignments />, VIEW, { "7": ["role.assign"] });
    const open = await screen.findByRole("button", { name: "Assign role" });
    await vi.waitFor(() => expect(open).toHaveProperty("disabled", false));
    // Existing Trust-wide assignments are not theirs to withdraw.
    expect(screen.queryByRole("button", { name: /^Withdraw/ })).toBeNull();

    await userEvent.click(open);
    const dialog = within(screen.getByRole("dialog"));
    expect(options(dialog.getByLabelText("Role"))).toEqual(["Choose a role", "Office Clerk"]);
    await userEvent.selectOptions(dialog.getByLabelText("Role"), "11");
    await userEvent.selectOptions(dialog.getByLabelText("Staff member"), "1");
    expect(dialog.getByRole("option", { name: "Whole Trust" })).toHaveProperty("disabled", true);
    expect(options(dialog.getByLabelText("School ID"))).toEqual(["Choose a school", "School 7"]);
    await userEvent.selectOptions(dialog.getByLabelText("School ID"), "7");
    await userEvent.click(dialog.getByRole("button", { name: "Assign role" }));
    await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
    expect(api.writes()[0].body).toMatchObject({ scope_type: "SCHOOL", school_id: 7, role_id: 11 });
  });

  it("offers no role carrying a permission the user lacks", async () => {
    mockApi();
    renderAs(<Assignments />, [...VIEW, "role.assign"]);
    const open = await screen.findByRole("button", { name: "Assign role" });
    await vi.waitFor(() => expect(open).toHaveProperty("disabled", false));
    expect(screen.getByRole("button", { name: /^Withdraw Office Clerk/ })).toBeTruthy();
    await userEvent.click(open);
    const dialog = within(screen.getByRole("dialog"));
    expect(options(dialog.getByLabelText("Role"))).toEqual(["Choose a role", "Office Clerk"]);
  });

  it("locks permissions the user lacks, and the role's status switch", async () => {
    mockApi();
    navigation.params = { roleId: "12" };
    renderAs(<RoleDetail />, [...VIEW, "role.manage"]);
    const unheld = await screen.findByRole("checkbox", { name: /Change organization details/ });
    expect(unheld).toHaveProperty("disabled", true);
    expect(screen.getByRole("checkbox", { name: /View members/ })).toHaveProperty("disabled", false);
    expect(screen.queryByRole("button", { name: "Deactivate role" })).toBeNull();
  });

  it("does not ask who is a Super Administrator without the permission to", async () => {
    const api = mockApi();
    renderAs(<Staff />, ["organization.view", "membership.view"]);
    expect((await screen.findAllByText("clerk@example.test")).length).toBeGreaterThan(0);
    expect(api.calls.some((call) => call.path.includes("super-admins"))).toBe(false);
  });

  it("says so when that check fails", async () => {
    const api = mockApi();
    const real = globalThis.fetch;
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) =>
      url.endsWith("/super-admins") ? new Response("{}", { status: 500 }) : real(url, init),
    );
    renderAs(<Staff />, VIEW);
    expect(await screen.findByText(/Super Administrator could not be checked/)).toBeTruthy();
    expect(api.calls.length).toBeGreaterThan(0);
  });
});
