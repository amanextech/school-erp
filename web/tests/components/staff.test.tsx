import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { MemberDetail } from "@/components/trusts/member-detail";
import { Staff } from "@/components/trusts/staff";

import { mockApi, renderInTrust } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const enabled = async (name: string) => {
  const button = screen.getByRole("button", { name });
  await vi.waitFor(() => expect(button).toHaveProperty("disabled", false));
  return button;
};

describe("Staff memberships", () => {
  it("filters members and keeps Super Admins out of ordinary removal", async () => {
    mockApi();
    renderInTrust(<Staff />);
    const table = await screen.findByRole("table", { name: "Staff members" });
    expect(within(table).queryByText("former@example.test")).toBeNull();
    expect(within(table).queryByRole("button", { name: "Remove trustee@example.test" })).toBeNull();
    expect(within(table).getByRole("link", { name: "Manage as Super Admin" })).toBeTruthy();

    await userEvent.selectOptions(screen.getByLabelText("Membership status"), "REVOKED");
    expect(screen.getByRole("link", { name: "former@example.test" })).toBeTruthy();
    await userEvent.type(screen.getByLabelText("Search by email"), "zzz");
    expect(screen.getByText("No matching staff members")).toBeTruthy();
  });

  it("removes a member with their version", async () => {
    const api = mockApi();
    renderInTrust(<Staff />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Remove clerk@example.test" }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Remove member" }));
    expect(await screen.findByText("clerk@example.test was removed.")).toBeTruthy();
    expect(api.writes()[0]).toMatchObject({
      path: "/organizations/9001/members/2/revoke",
      body: { expected_row_version: 3 },
    });
  });

  it("invites staff into a custom role only, with scope rules", async () => {
    const api = mockApi();
    renderInTrust(<Staff />);
    await userEvent.click(await enabled("Invite staff member"));
    const dialog = within(screen.getByRole("dialog", { name: "Invite a staff member" }));
    const role = dialog.getByLabelText("Role");
    expect(within(role).queryByRole("option", { name: "Tenant Super Admin" })).toBeNull();

    await userEvent.type(dialog.getByLabelText("Email"), "teacher@example.test");
    await userEvent.selectOptions(role, "12");
    expect(dialog.getByRole("option", { name: "One school" })).toHaveProperty("disabled", true);

    await userEvent.selectOptions(role, "11");
    await userEvent.selectOptions(dialog.getByLabelText("Applies to"), "SCHOOL");
    await userEvent.click(dialog.getByRole("button", { name: "Create invitation" }));
    expect(dialog.getByText("Enter the school ID as a number.")).toBeTruthy();
    await userEvent.type(dialog.getByLabelText("School ID"), "7");
    await userEvent.click(dialog.getByRole("button", { name: "Create invitation" }));
    expect(await screen.findByText(/Invitation recorded for teacher/)).toBeTruthy();
    expect(api.writes()[0].body).toMatchObject({
      invited_email: "teacher@example.test",
      role_id: 11,
      scope_type: "SCHOOL",
      school_id: 7,
    });
  });

  it("withdraws a pending staff invitation and reports a conflict", async () => {
    const api = mockApi();
    const message = "Only pending invitations can be revoked.";
    api.fail("POST /organizations/9001/members/invitations/201/revoke", 409, message);
    renderInTrust(<Staff />);
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Withdraw invitation for new.teacher@example.test",
      }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Withdraw invitation" }));
    expect(await screen.findByText(message)).toBeTruthy();
  });

  it("shows member details with roles, and assigns and withdraws a role", async () => {
    const api = mockApi();
    navigation.params = { membershipId: "2" };
    renderInTrust(<MemberDetail />);
    expect(await screen.findByRole("heading", { name: "clerk@example.test" })).toBeTruthy();
    await userEvent.click(await enabled("Assign role"));
    const dialog = within(screen.getByRole("dialog", { name: "Assign a role" }));
    await userEvent.selectOptions(dialog.getByLabelText("Role"), "12");
    await userEvent.click(dialog.getByRole("button", { name: "Assign role" }));
    expect(await screen.findByText("Role assigned.")).toBeTruthy();
    expect(api.writes()[0].body).toEqual({
      membership_id: 2,
      role_id: 12,
      scope_type: "TENANT",
      school_id: null,
      ends_at: null,
    });

    await userEvent.click(await screen.findByRole("button", { name: "Withdraw Office Clerk" }));
    await userEvent.click(screen.getByRole("button", { name: "Withdraw role" }));
    await vi.waitFor(() =>
      expect(api.writes()[1]).toMatchObject({
        path: "/organizations/9001/role-assignments/101/revoke",
        body: { expected_row_version: 4 },
      }),
    );
  });

  it("shows forbidden for a caller without member access", async () => {
    const api = mockApi();
    api.fail("GET /organizations/9001/members", 403);
    renderInTrust(<Staff />);
    expect(await screen.findByText("You don’t have access to this")).toBeTruthy();
  });
});
