import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { SuperAdmins } from "@/components/trusts/super-admins";

import { mockApi, renderInTrust } from "../support/harness";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const twoAdmins = () => {
  const api = mockApi();
  api.data.assignments.push({ ...api.data.assignments[0], id: 102, membership_id: 2 });
  return api;
};

const openRemoval = async () => {
  await userEvent.click(
    await screen.findByRole("button", { name: "Remove Super Administrator clerk@example.test" }),
  );
  return within(screen.getByRole("dialog", { name: "Remove Super Administrator?" }));
};

describe("Super Administrators", () => {
  it("protects the only active administrator", async () => {
    mockApi();
    renderInTrust(<SuperAdmins />);
    expect(await screen.findByText("Protected: only one")).toBeTruthy();
    expect(screen.getByText(/is the only active Super Administrator/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Remove Super Administrator/ })).toBeNull();
  });

  it("removes an assignment with its version after confirmation", async () => {
    const api = twoAdmins();
    renderInTrust(<SuperAdmins />);
    const dialog = await openRemoval();
    expect(api.writes()).toHaveLength(0);
    await userEvent.click(dialog.getByRole("button", { name: "Remove Super Administrator" }));
    expect(await screen.findByText(/is no longer a Super Administrator/)).toBeTruthy();
    expect(api.writes()[0]).toMatchObject({
      path: "/organizations/9001/super-admins/102/revoke",
      body: { expected_row_version: 4 },
    });
  });

  it("shows the server's last-administrator refusal", async () => {
    const api = twoAdmins();
    const message = "The organization would be left without an administrator.";
    api.fail("POST /organizations/9001/super-admins/102/revoke", 409, message);
    renderInTrust(<SuperAdmins />);
    const dialog = await openRemoval();
    await userEvent.click(dialog.getByRole("button", { name: "Remove Super Administrator" }));
    expect(await dialog.findByText(message)).toBeTruthy();
  });

  it("creates and withdraws invitations, saying no email is sent", async () => {
    const api = mockApi();
    renderInTrust(<SuperAdmins />);
    await userEvent.click(await screen.findByRole("button", { name: "Invite Super Administrator" }));
    const dialog = within(screen.getByRole("dialog", { name: "Invite a Super Administrator" }));
    await userEvent.type(dialog.getByLabelText("Email"), "third@example.test");
    await userEvent.click(dialog.getByRole("button", { name: "Create invitation" }));
    expect(await screen.findByText(/A notice is queued where messaging is set up/)).toBeTruthy();
    const sent = api.writes()[0].body as { invited_email: string; expires_at: string };
    expect(sent.invited_email).toBe("third@example.test");
    expect(Date.parse(sent.expires_at)).toBeGreaterThan(Date.now() + 6 * 86_400_000);

    await userEvent.click(
      await screen.findByRole("button", {
        name: "Withdraw invitation for second.trustee@example.test",
      }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Withdraw invitation" }));
    expect(await screen.findByText("Withdrawn")).toBeTruthy();
    expect(api.writes()[1].path).toBe("/organizations/9001/super-admins/invitations/200/revoke");
  });

  it("shows forbidden when the caller may not view administrators", async () => {
    const api = mockApi();
    api.fail("GET /organizations/9001/super-admins", 403);
    renderInTrust(<SuperAdmins />);
    expect(await screen.findByText("You don’t have access to this")).toBeTruthy();
  });
});
