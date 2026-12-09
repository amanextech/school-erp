import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AcceptInvitation } from "@/components/invitations/accept";
import { SessionProvider } from "@/lib/session";

import { mockApi } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

function open(token: string | null, setUp?: (api: ReturnType<typeof mockApi>) => void) {
  const api = mockApi();
  setUp?.(api);
  window.history.replaceState(null, "", `/invitations/accept${token ? `?token=${token}` : ""}`);
  render(
    <SessionProvider>
      <AcceptInvitation />
    </SessionProvider>,
  );
  return api;
}
const accept = () => screen.findByRole("button", { name: "Accept invitation" });

describe("Invitation acceptance", () => {
  it("removes the token from the address and stores it nowhere", async () => {
    const api = open("valid-token");
    expect(window.location.search).toBe("");
    expect(await screen.findByText("Office Clerk")).toBeTruthy();
    expect(screen.getByText("n***@example.test")).toBeTruthy();
    expect(screen.getByText("Whole Trust")).toBeTruthy();
    expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }])).not.toContain(
      "valid-token",
    );
    expect(document.body.innerHTML).not.toContain("valid-token");
    // Sent only in request bodies, never in a URL.
    expect(api.calls.some((call) => call.path.includes("valid-token"))).toBe(false);
  });

  it("accepts nothing until asked, then goes where the server says", async () => {
    const api = open("valid-token");
    const button = await accept();
    expect(api.writes().map((call) => call.path)).toEqual(["/invitations/check"]);
    await userEvent.click(button);
    await vi.waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/trusts/9001"));
    const sent = api.writes().at(-1)!;
    expect(sent).toMatchObject({ path: "/invitations/accept", body: { token: "valid-token" } });
    expect(sent.headers["X-CSRF-Token"]).toBe("csrf-synthetic-1");
  });

  it("explains the next step to a signed-out visitor", async () => {
    const api = open("valid-token", (mock) => {
      mock.data.persona = "signed_out";
    });
    expect(await screen.findByText("Office Clerk")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Sign in to accept" })).toBeTruthy();
    expect(screen.getByText(/then return to this tab to accept/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Accept invitation" })).toBeNull();
    expect(api.writes()[0].headers["X-CSRF-Token"]).toBeUndefined();
  });

  it.each([
    ["expired-token", "This invitation has expired"],
    ["revoked-token", "This invitation was withdrawn"],
    ["used-token", "This invitation has already been used"],
    ["unknown-token", "Invitation not recognised"],
  ])("explains %s", async (token, title) => {
    open(token);
    expect(await screen.findByRole("heading", { name: title })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Accept invitation" })).toBeNull();
  });

  it("explains a mismatched account", async () => {
    navigation.replace.mockClear();
    const api = open("valid-token");
    api.fail("POST /invitations/accept", 403);
    await userEvent.click(await accept());
    expect(
      await screen.findByText(/Sign in with the invited address \(n\*\*\*@example.test\)/),
    ).toBeTruthy();
    expect(navigation.replace).not.toHaveBeenCalled();
  });

  it("does not offer acceptance with an unverified email", async () => {
    open("valid-token", (mock) => {
      mock.data.invitationEmailVerified = false;
    });
    expect(await screen.findByText(/email address is not verified/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Accept invitation" })).toBeNull();
  });

  it("asks for the link again when there is no token", async () => {
    const api = open(null);
    expect(
      await screen.findByRole("heading", { name: "Open your invitation link again" }),
    ).toBeTruthy();
    expect(api.writes()).toHaveLength(0);
  });

  it("recovers from a network failure", async () => {
    const api = open("valid-token", (mock) => mock.offline("POST /invitations/check"));
    expect(await screen.findByText("Can’t reach the server")).toBeTruthy();
    api.recover();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Office Clerk")).toBeTruthy();
  });
});

describe("Invitation continuity through sign-in", () => {
  it("signs in beside the invitation and accepts on return", async () => {
    const api = open("valid-token", (mock) => {
      mock.data.persona = "signed_out";
      mock.data.loginConfigured = true;
    });
    const link = await screen.findByRole("link", { name: "Sign in (opens a new tab)" });
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
    expect(link.getAttribute("href")).toBe("/api/v1/auth/login?next=%2F");

    // The person signs in on the other tab, then comes back to this one.
    api.data.persona = "superadmin";
    window.dispatchEvent(new Event("focus"));
    await userEvent.click(await accept());
    await vi.waitFor(() =>
      expect(api.writes().at(-1)).toMatchObject({
        path: "/invitations/accept",
        body: { token: "valid-token" },
      }),
    );
    expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie])).not.toContain(
      "valid-token",
    );
  });

  it("accepts nothing if the sign-in changed under the page", async () => {
    const api = open("valid-token");
    const button = await accept();
    api.data.sessionId = 7002;
    api.data.csrf = "csrf-of-the-other-session"; // tokens are bound to their session
    await userEvent.click(button);
    expect(await screen.findByText(/Your sign-in changed/)).toBeTruthy();
    // The one attempt was refused by the CSRF check; it was not repeated for the new user.
    expect(api.writes().filter((call) => call.path === "/invitations/accept")).toHaveLength(1);
  });
});
