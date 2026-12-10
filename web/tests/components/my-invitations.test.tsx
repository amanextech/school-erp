import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { MyInvitations } from "@/components/trusts/my-invitations";

import { mockApi } from "../support/harness";

const mine = (state: string) => ({
  id: 7,
  organization_id: 9001,
  organization_name: "Saraswati Vidya Mandal",
  role_name: "Super Administrator",
  is_super_admin: true,
  scope_type: "TENANT",
  school_id: null,
  expires_at: "2099-01-01T00:00:00Z",
  state,
});

describe("invitations for my verified email", () => {
  it("shows nothing when there are none", async () => {
    mockApi().data.myInvitations = [];
    const { container } = render(<MyInvitations />);
    await new Promise((r) => setTimeout(r, 50));
    expect(container.textContent).toBe("");
  });

  it("accepts an available invitation and says so", async () => {
    const api = mockApi();
    api.data.myInvitations = [mine("AVAILABLE")];
    render(<MyInvitations />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Accept invitation to Saraswati Vidya Mandal" }),
    );
    expect(await screen.findByText(/You now have access to Saraswati Vidya Mandal/)).toBeTruthy();
    expect(api.writes()[0].path).toBe("/invitations/7/accept");
  });

  it("offers no action on an expired invitation", async () => {
    mockApi().data.myInvitations = [mine("EXPIRED")];
    render(<MyInvitations />);
    expect(await screen.findByText("Expired")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Accept/ })).toBeNull();
  });
});
