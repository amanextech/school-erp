import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Assignments } from "@/components/trusts/assignments";
import { NewRole, RoleDetail, RoleList } from "@/components/trusts/roles";

import { mockApi, renderInTrust } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

describe("Roles and permissions", () => {
  it("lists roles, templates, and the permission catalogue, marking protected roles", async () => {
    mockApi();
    renderInTrust(<RoleList />);
    expect(await screen.findByRole("link", { name: "Office Clerk" })).toBeTruthy();
    expect(screen.getAllByText("Protected system role")).toHaveLength(1);
    expect(screen.getByRole("tab", { name: "Role Templates (1)" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Permission Catalogue (4)" })).toBeTruthy();

    await userEvent.click(screen.getByRole("tab", { name: "Role Templates (1)" }));
    expect(await screen.findByText("School Principal")).toBeTruthy();
    expect(screen.getByText(/Product role templates are immutable/)).toBeTruthy();
  });

  it("creates a role with selected permissions", async () => {
    const api = mockApi();
    renderInTrust(<NewRole />);
    await userEvent.click(await screen.findByRole("button", { name: "Create role" }));
    expect(screen.getByText("Choose at least one permission.")).toBeTruthy();
    await userEvent.type(screen.getByLabelText("Role name"), "Admission Officer");
    await userEvent.click(screen.getByRole("checkbox", { name: /View members/ }));
    await userEvent.click(screen.getByRole("button", { name: "Create role" }));
    await vi.waitFor(() => expect(navigation.push).toHaveBeenCalledWith("/trusts/9001/roles/13"));
    expect(api.writes()[0].body).toEqual({
      role_code: "ADMISSION_OFFICER",
      display_name: "Admission Officer",
      description: null,
      scope_type: "TENANT",
      school_id: null,
      permissions: ["membership.view"],
    });
  });

  it("previews impact before saving permission changes, and reports a version conflict", async () => {
    const api = mockApi();
    navigation.params = { roleId: "11" };
    renderInTrust(<RoleDetail />);
    await userEvent.click(await screen.findByRole("checkbox", { name: /View roles/ }));
    // First click runs impact preview instead of immediately mutating the role.
    await userEvent.click(screen.getByRole("button", { name: "Save role" }));
    expect(await screen.findByText("Impact preview (not saved yet)")).toBeTruthy();
    expect(screen.getByText(/Adding \(1\):/)).toBeTruthy();
    // Second click confirms and submits the PATCH.
    await userEvent.click(screen.getByRole("button", { name: "Save role" }));
    expect(await screen.findByText("Role saved.")).toBeTruthy();
    const patchCall = api.writes().find((w) => w.method === "PATCH");
    expect(patchCall?.body).toEqual({
      expected_row_version: 2,
      permissions: ["membership.view", "organization.view", "role.view"],
    });

    api.data.roles[1].row_version = 99;
    await userEvent.type(screen.getByLabelText("Role name"), " II");
    await userEvent.click(screen.getByRole("button", { name: "Save role" }));
    expect(await screen.findByText(/The record was changed by someone else/i)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Load the latest version" }));
    await vi.waitFor(() =>
      expect(screen.getByLabelText("Role name")).toHaveProperty("value", "Office Clerk"),
    );
  });

  it("deactivates a role after confirmation, and explains refusal", async () => {
    const api = mockApi();
    navigation.params = { roleId: "11" };
    api.fail("PATCH /organizations/9001/roles/11", 403);
    renderInTrust(<RoleDetail />);
    await userEvent.click(await screen.findByRole("button", { name: "Deactivate role" }));
    await userEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText(/don’t have permission to change this role/)).toBeTruthy();
    api.recover();
    await userEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText("Role deactivated.")).toBeTruthy();
    expect(api.writes()[1].body).toEqual({ expected_row_version: 2, status: "INACTIVE" });
  });

  it("does not allow a protected role to be edited", async () => {
    mockApi();
    navigation.params = { roleId: "10" };
    renderInTrust(<RoleDetail />);
    expect(await screen.findByText(/built in and cannot be edited/)).toBeTruthy();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("button", { name: /Save|Deactivate/ })).toBeNull();
  });

  it("lists assignments and never offers the protected role", async () => {
    const api = mockApi();
    renderInTrust(<Assignments />);
    const table = await screen.findByRole("table", { name: "Role assignments" });
    expect(within(table).getByRole("link", { name: "Manage as Super Admin" })).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "Assign role" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.queryByRole("option", { name: "Tenant Super Admin" })).toBeNull();
    expect(dialog.queryByRole("option", { name: "former@example.test" })).toBeNull();
    await userEvent.click(dialog.getByRole("button", { name: "Assign role" }));
    expect(dialog.getByText("Choose a staff member.")).toBeTruthy();

    api.fail("POST /organizations/9001/role-assignments", 409, "The member is not active.");
    await userEvent.selectOptions(dialog.getByLabelText("Staff member"), "2");
    await userEvent.selectOptions(dialog.getByLabelText("Role"), "12");
    await userEvent.click(dialog.getByRole("button", { name: "Assign role" }));
    expect(await dialog.findByText("The member is not active.")).toBeTruthy();
    expect(dialog.getByRole("option", { name: "Whole Trust" })).toHaveProperty("disabled", false);
    api.recover();
    await userEvent.click(dialog.getByRole("button", { name: "Assign role" }));
    expect(await screen.findByText("Role assigned.")).toBeTruthy();
    expect(api.writes().at(-1)?.body).toMatchObject({
      membership_id: 2, role_id: 12, scope_type: "TENANT", school_id: null,
    });
  });
});
