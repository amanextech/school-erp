import { render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { AppShell, SessionGate } from "@/components/app-shell";
import { Assignments } from "@/components/trusts/assignments";
import { TrustProfile } from "@/components/trusts/profile";
import { RequirePermission, RequirePlatformOwner } from "@/components/trusts/require";
import { RoleDetail, RoleList } from "@/components/trusts/roles";
import { Staff } from "@/components/trusts/staff";
import { SuperAdmins } from "@/components/trusts/super-admins";
import { TrustList } from "@/components/trusts/trust-list";
import { TrustShell } from "@/components/trusts/trust-shell";
import { SessionContext, useAccess } from "@/lib/session";

import { mockApi, renderInTrust, signedInAs } from "../support/harness";
import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const app = () =>
  render(
    <AppShell>
      <SessionGate>
        <p>private records</p>
      </SessionGate>
    </AppShell>,
  );
const mainNav = () => within(screen.getByRole("navigation", { name: "Main" }));

function withMe(me: ReturnType<typeof meFor>) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <SessionContext.Provider
        value={{ status: { state: "ready", me }, retry: () => {}, signOut: vi.fn() }}
      >
        {children}
      </SessionContext.Provider>
    );
  };
}

function viewer(permissions?: string[]) {
  const data = createData();
  data.persona = "viewer";
  const me = meFor(data);
  if (permissions) me.memberships[0].tenant_permissions = permissions;
  return me;
}

describe("Current user and permissions", () => {
  it("maps tenant and school permissions from /auth/me", () => {
    const me = viewer();
    me.memberships[0].school_permissions = { "7": ["role.assign"] };
    const { result } = renderHook(() => useAccess(9001), { wrapper: withMe(me) });
    expect(result.current.can("membership.view")).toBe(true);
    expect(result.current.can("role.assign")).toBe(false);
    expect(result.current.can("role.assign", 7)).toBe(true);
    expect(result.current.can("role.assign", 8)).toBe(false);
    expect(result.current.membership?.membership_id).toBe(2);
    expect(result.current.isPlatformOwner).toBe(false);
  });

  it("denies everything when the user is unknown or the Trust is not theirs", () => {
    expect(renderHook(() => useAccess(9001)).result.current.can("organization.view")).toBe(false);
    const other = renderHook(() => useAccess(1234), { wrapper: withMe(viewer()) });
    expect(other.result.current.can("organization.view")).toBe(false);
  });

  it("shows tenant navigation to a member and platform navigation to the owner", async () => {
    const api = mockApi();
    const first = app();
    await screen.findByText("private records");
    expect(mainNav().getByRole("link", { name: "Organizations" })).toBeTruthy();
    expect(mainNav().queryByRole("link", { name: "Register Trust" })).toBeNull();
    expect(screen.getByText("trustee@example.test")).toBeTruthy();
    first.unmount();

    api.data.persona = "owner";
    app();
    await screen.findByText("private records");
    expect(mainNav().getByRole("link", { name: "Register Trust" })).toBeTruthy();
    expect(mainNav().getByRole("link", { name: "Platform administration" })).toBeTruthy();
    expect(mainNav().queryByRole("link", { name: "Organizations" })).toBeNull();
  });

  it("keeps platform pages to the owner and Trust records from platform accounts", () => {
    const api = mockApi();
    render(signedInAs(<RequirePlatformOwner>owner tools</RequirePlatformOwner>));
    expect(screen.queryByText("owner tools")).toBeNull();
    render(signedInAs(<TrustList />, "owner"));
    expect(screen.getByText("Trust records are private to each Trust")).toBeTruthy();
    expect(api.calls).toHaveLength(0);
  });

  it("loads nothing for a section the user may not read", () => {
    const api = mockApi();
    renderInTrust(
      <RequirePermission codes={["role.manage"]}>
        <RoleList />
      </RequirePermission>,
      undefined,
      undefined,
      "viewer",
    );
    expect(screen.getByText("Not available to your account")).toBeTruthy();
    expect(api.calls).toHaveLength(0);
  });

  it("shows only the tabs the user can read", async () => {
    mockApi();
    navigation.params = { trustId: "9001" };
    const Wrapper = withMe(viewer(["organization.view", "membership.view"]));
    render(<TrustShell>content</TrustShell>, { wrapper: Wrapper });
    const tabs = within(await screen.findByRole("navigation", { name: "Trust sections" }));
    expect(tabs.getAllByRole("link").map((link) => link.textContent)).toEqual(["Profile", "Staff", "Approvals"]);
  });

  it.each([
    ["profile", TrustProfile, /Edit details/, "Profile and contact details"],
    ["staff", Staff, /Remove|Invite|Withdraw/, "clerk@example.test"],
    ["super admins", SuperAdmins, /Remove|Invite|Withdraw/, "second.trustee@example.test"],
    ["roles", RoleList, /New role/, "Office Clerk"],
    ["assignments", Assignments, /Assign role|^Withdraw /, "clerk@example.test"],
  ])("offers a read-only user no actions on %s", async (_name, Screen, action, loaded) => {
    mockApi();
    renderInTrust(<Screen />, undefined, undefined, "viewer");
    expect((await screen.findAllByText(loaded)).length).toBeGreaterThan(0);
    await vi.waitFor(() => expect(screen.queryByRole("status", { name: /Loading/ })).toBeNull());
    expect(screen.queryByRole("button", { name: action })).toBeNull();
    expect(screen.queryByRole("link", { name: action })).toBeNull();
  });

  it("shows a role read-only without role.manage", async () => {
    mockApi();
    navigation.params = { roleId: "11" };
    renderInTrust(<RoleDetail />, undefined, undefined, "viewer");
    expect(await screen.findByText("You can view this role but not change it.")).toBeTruthy();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
});

describe("Session", () => {
  it("shows sign-in when there is no session", async () => {
    const api = mockApi();
    api.data.persona = "signed_out";
    app();
    expect(await screen.findByRole("heading", { name: "Sign in required" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Sign in" }).getAttribute("href")).toBe("/?next=%2Ftrusts%2F9001");
    expect(screen.queryByText("private records")).toBeNull();
    expect(screen.queryByLabelText(/password/i)).toBeNull();
  });

  it("offers sign-in once a provider is configured", async () => {
    const api = mockApi();
    api.data.persona = "signed_out";
    api.data.loginConfigured = true;
    navigation.pathname = "/trusts/9001";
    app();
    const link = await screen.findByRole("link", { name: "Sign in" });
    expect(link.getAttribute("href")).toBe("/?next=%2Ftrusts%2F9001");
  });

  it("removes records when the session expires", async () => {
    const api = mockApi();
    app();
    await screen.findByText("private records");
    api.data.persona = "signed_out";
    window.dispatchEvent(new Event("focus"));
    expect(await screen.findByRole("heading", { name: "Sign in required" })).toBeTruthy();
    expect(screen.queryByText("private records")).toBeNull();
  });

  it("keeps the screen through a dropped connection, and re-reads permissions", async () => {
    const api = mockApi();
    app();
    await screen.findByText("private records");
    api.offline("GET /auth/me");
    window.dispatchEvent(new Event("focus"));
    await vi.waitFor(() => expect(api.calls.length).toBeGreaterThan(1));
    expect(screen.getByText("private records")).toBeTruthy();

    api.recover();
    api.data.persona = "owner";
    window.dispatchEvent(new Event("focus"));
    expect(await screen.findByRole("link", { name: "Platform administration" })).toBeTruthy();
  });

  it("explains a backend that cannot be reached", async () => {
    const api = mockApi();
    api.offline("GET /auth/me");
    app();
    expect(await screen.findByText("Can’t reach the server")).toBeTruthy();
    api.recover();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("private records")).toBeTruthy();
  });

  it("signs out with CSRF and removes records", async () => {
    const api = mockApi();
    app();
    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    // AUTH-ROUTING-001-R2: back to the institutional entry, which confirms the sign-out.
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/?signed_out=1"));
    expect(screen.queryByText("private records")).toBeNull();
    const [logout] = api.writes();
    expect(logout.path).toBe("/auth/logout");
    expect(logout.headers["X-CSRF-Token"]).toBe("csrf-synthetic-1");
  });

  it("says so when sign-out fails", async () => {
    const api = mockApi();
    api.fail("POST /auth/logout", 500);
    app();
    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByText(/you are still signed in/)).toBeTruthy();
    expect(screen.getByText("private records")).toBeTruthy();
  });
});
