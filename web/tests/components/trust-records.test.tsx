import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AppShell, SessionGate } from "@/components/app-shell";
import { TrustList } from "@/components/trusts/trust-list";
import { TrustShell } from "@/components/trusts/trust-shell";

import { mockApi, signedInAs } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

describe("Trust records", () => {
  it("lists Trusts with status and a link to details, and searches them", async () => {
    mockApi();
    render(<TrustList />);
    const table = await screen.findByRole("table", { name: "Organizations" });
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(within(table).getByRole("link", { name: "Saraswati Vidya Mandal" })).toHaveProperty(
      "pathname",
      "/trusts/9001",
    );

    await userEvent.type(screen.getByLabelText("Search by name"), "navjivan");
    expect(screen.queryByRole("link", { name: "Saraswati Vidya Mandal" })).toBeNull();

    await userEvent.selectOptions(screen.getByLabelText("Status"), "INACTIVE");
    expect(screen.getByText("No matching Trusts")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByRole("link", { name: "Saraswati Vidya Mandal" })).toBeTruthy();
  });

  it("reads every page of the list", async () => {
    const api = mockApi();
    const first = api.data.organizations[0];
    for (let id = 1; id <= 150; id += 1) api.data.organizations.push({ ...first, id });
    render(<TrustList />);
    expect(await screen.findByText(/152 of 152 shown/)).toBeTruthy();
    // Two pages of Trusts, plus the check for invitations addressed to this account.
    expect(api.calls.filter((call) => call.path.startsWith("/organizations"))).toHaveLength(2);
  });

  it("shows an empty state", async () => {
    const api = mockApi();
    api.data.organizations.length = 0;
    render(<TrustList />);
    expect(await screen.findByText("No Trusts to show")).toBeTruthy();
  });

  it.each([
    [403, "You don’t have access to this"],
    [500, "Something went wrong"],
  ])("explains a %i response and can retry", async (status, title) => {
    const api = mockApi();
    api.fail("GET /organizations", status);
    render(<TrustList />);
    expect(await screen.findByText(title)).toBeTruthy();
    api.recover();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("table", { name: "Organizations" })).toBeTruthy();
  });

  it("explains a network failure", async () => {
    const api = mockApi();
    api.offline("GET /organizations");
    render(<TrustList />);
    expect(await screen.findByText("Can’t reach the server")).toBeTruthy();
  });

  it("removes records and asks for sign-in when the session has ended", async () => {
    const api = mockApi();
    api.fail("GET /organizations", 401);
    render(
      <AppShell>
        <SessionGate>
          <TrustList />
        </SessionGate>
      </AppShell>,
    );
    expect(await screen.findByRole("heading", { name: "Sign in required" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Organizations" })).toBeNull();
  });

  it("shows a Trust's tabs only after the server returns it", async () => {
    const api = mockApi();
    navigation.params = { trustId: "9001" };
    api.fail("GET /organizations/9001", 403);
    render(signedInAs(<TrustShell>private content</TrustShell>));
    expect(await screen.findByText("You don’t have access to this")).toBeTruthy();
    expect(screen.queryByText("private content")).toBeNull();

    api.recover();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("navigation", { name: "Trust sections" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Profile" }).getAttribute("aria-current")).toBe("page");
  });

  it("does not call the API for an invalid Trust address", async () => {
    const api = mockApi();
    navigation.params = { trustId: "abc" };
    render(<TrustShell>private content</TrustShell>);
    expect(await screen.findByText("Not found")).toBeTruthy();
    expect(api.calls).toHaveLength(0);
  });
});
