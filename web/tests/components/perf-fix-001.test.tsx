import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { LegalStatusBanner } from "@/components/legal/legal-status-banner";
import { isRoutineMutation, onAccessMayHaveChanged, request, sessionState } from "@/lib/api/client";
import { useCapabilities } from "@/lib/capabilities";
import { SessionContext, SessionProvider, useSession } from "@/lib/session";
import { SharedDataProvider } from "@/lib/shared-data";
import { useWorkspace, WorkspaceProvider } from "@/lib/workspace";

import { mockApi } from "../support/harness";
import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

describe("PERF-FIX-001 which changes re-read access", () => {
  it.each([
    "/organizations/1/campuses",
    "/organizations/1/campuses/2",
    "/organizations/1/campuses/2/buildings/3/floors",
    "/organizations/1/schools/2/students",
    "/organizations/1/schools/2/students/3/guardians/4/verify",
    "/organizations/1/schools/2/working-patterns/3/activate",
    "/organizations/1/schools/2/academic-configs/3/subject-groups",
    "/organizations/1/schools/2/academic-years/3/terms/4",
    "/organizations/1/trust-documents/2/versions",
  ])("treats %s as routine", (path) => expect(isRoutineMutation(path)).toBe(true));

  it.each([
    "/organizations",
    "/organizations/1",
    "/organizations/1/roles",
    "/organizations/1/role-assignments/2/revoke",
    "/organizations/1/members/2/revoke",
    "/organizations/1/members/invitations",
    "/organizations/1/super-admins/invitations",
    "/organizations/1/delegations",
    "/organizations/1/approval-delegations",
    "/organizations/1/approvals/2/approve",
    "/organizations/1/support-grants",
    "/organizations/1/activate",
    "/organizations/1/schools",
    "/organizations/1/schools/2",
    "/organizations/1/schools/2/lifecycle",
    "/organizations/1/schools/2/teaching-assignments",
    "/organizations/1/schools/2/academic-years/3/lifecycle",
    "/organizations/1/campuses-and-roles",
    "/organizations/1/something-new",
    "/auth/me/profile",
    "/auth/password/change",
    "/invitations/accept",
    "/platform/operators/1/roles/grant",
  ])("re-reads access after %s", (path) => expect(isRoutineMutation(path)).toBe(false));

  it("stays quiet after a routine change, and speaks after a refusal or an unknown one", async () => {
    let status = 200;
    vi.stubGlobal("fetch", async (url: string) => {
      if (url.endsWith("/auth/csrf")) {
        return json(200, { csrf_token: "c", header_name: "X-CSRF-Token", expires_at: "2999-01-01T00:00:00Z" });
      }
      return json(status, status === 200 ? { id: 1 } : { code: "FORBIDDEN" });
    });
    const heard = vi.fn();
    const stop = onAccessMayHaveChanged(heard);
    await request("POST", "/organizations/1/campuses", { body: {} });
    expect(heard).toHaveBeenCalledTimes(0);
    await request("POST", "/organizations/1/something-new", { body: {} });
    expect(heard).toHaveBeenCalledTimes(1);
    status = 403;
    await request("POST", "/organizations/1/campuses", { body: {} });
    expect(heard).toHaveBeenCalledTimes(2);
    stop();
  });
});

describe("PERF-FIX-001 shared capabilities", () => {
  function Probe() {
    const capabilities = useCapabilities();
    return <p>{capabilities.loading ? "loading" : capabilities.failed ? "failed" : `email ${capabilities.email}`}</p>;
  }

  it("asks once for every caller, and keeps the answer across screens", async () => {
    const api = mockApi();
    api.reply("GET /auth/capabilities", 200, { email_codes: true, mobile_codes: false, assisted_recovery: false });
    const view = render(
      <SharedDataProvider>
        <Probe />
        <Probe />
      </SharedDataProvider>,
    );
    expect(await screen.findAllByText("email true")).toHaveLength(2);
    view.rerender(
      <SharedDataProvider>
        <Probe key="next screen" />
      </SharedDataProvider>,
    );
    expect(screen.getByText("email true")).toBeTruthy();
    expect(api.calls).toHaveLength(1);
  });

  it("offers nothing when the answer fails, and asks again on the next screen", async () => {
    const api = mockApi();
    api.offline("GET /auth/capabilities");
    const view = render(
      <SharedDataProvider>
        <Probe />
      </SharedDataProvider>,
    );
    expect(await screen.findByText("failed")).toBeTruthy();
    api.recover();
    api.reply("GET /auth/capabilities", 200, { email_codes: true });
    view.rerender(
      <SharedDataProvider>
        <Probe key="next screen" />
      </SharedDataProvider>,
    );
    expect(await screen.findByText("email true")).toBeTruthy();
    expect(api.calls).toHaveLength(2);
  });
});

describe("PERF-FIX-001 legal status", () => {
  const owed = (title: string) => ({
    action_required: true,
    documents: [
      {
        document_code: "X",
        action_required: true,
        action: "ACCEPTED",
        reason: "NEW",
        current_version: { id: 1, title, version_label: "1" },
      },
    ],
  });

  function signedIn(userId: number, children: ReactNode) {
    const me = meFor(createData());
    me.user.id = userId;
    return (
      <SessionContext.Provider
        value={{ status: { state: "ready", me }, retry: () => {}, signOut: vi.fn() }}
      >
        {children}
      </SessionContext.Provider>
    );
  }

  it("asks once per account and never shows one account another's answer", async () => {
    const api = mockApi();
    api.reply("GET /account/legal-status", 200, owed("First account terms"));
    const tree = (userId: number, screenKey: string) => (
      <SharedDataProvider>{signedIn(userId, <LegalStatusBanner key={screenKey} />)}</SharedDataProvider>
    );
    const view = render(tree(1, "a"));
    expect(await screen.findByText(/First account terms/)).toBeTruthy();
    view.rerender(tree(1, "b"));
    expect(screen.getByText(/First account terms/)).toBeTruthy();
    expect(api.calls).toHaveLength(1);

    api.reply("GET /account/legal-status", 200, owed("Second account terms"));
    view.rerender(tree(2, "b"));
    expect(screen.queryByText(/First account terms/)).toBeNull();
    expect(await screen.findByText(/Second account terms/)).toBeTruthy();
    expect(api.calls).toHaveLength(2);
  });
});

describe("PERF-FIX-001 returning to the tab", () => {
  const focus = () => act(async () => void window.dispatchEvent(new Event("focus")));
  const session = () =>
    renderHook(() => useSession(), {
      wrapper: ({ children }) => <SessionProvider>{children}</SessionProvider>,
    });

  it("shares one request between events, then waits, but not after a failed one", async () => {
    const api = mockApi();
    const me = () => api.calls.filter((call) => call.path === "/auth/me").length;
    const { result } = session();
    await waitFor(() => expect(result.current.status.state).toBe("ready"));

    api.offline("GET /auth/me");
    await focus();
    expect(me()).toBe(2);
    api.recover();

    await act(async () => {
      for (let i = 0; i < 5; i++) window.dispatchEvent(new Event("focus"));
    });
    expect(me()).toBe(3);
    await focus();
    expect(me()).toBe(3);
  });

  it("still notices an ended session and a later sign-in", async () => {
    mockApi();
    const { result } = session();
    await waitFor(() => expect(result.current.status.state).toBe("ready"));
    await focus();
    act(() => sessionState.end());
    expect(result.current.status.state).toBe("signed_out");
    await focus();
    await waitFor(() => expect(result.current.status.state).toBe("ready"));
  });
});

describe("PERF-FIX-001 workspace permissions changed by someone else", () => {
  it("reselects only when /auth/me reports different permissions", async () => {
    const api = mockApi();
    api.reply("GET /auth/workspaces", 200, {
      workspaces: [{ organization_id: 9001, workspace_type: "TRUST", school_id: null }],
      recommended_entry: "TRUST",
    });
    api.reply("POST /auth/workspaces/select", 200, {
      context_token: "t",
      organization_id: 9001,
      scope_type: "TENANT",
      school_id: null,
      permissions: ["organization.view"],
    });
    const selects = () => api.calls.filter((c) => c.path === "/auth/workspaces/select").length;
    let me = { ...meFor(createData()), is_platform_operator: false };
    const { result, rerender } = renderHook(() => useWorkspace(), {
      wrapper: ({ children }) => (
        <SessionContext.Provider
          value={{ status: { state: "ready", me }, retry: () => {}, signOut: vi.fn() }}
        >
          <WorkspaceProvider>{children}</WorkspaceProvider>
        </SessionContext.Provider>
      ),
    });
    await waitFor(() => expect(result.current.status.state).toBe("ready"));
    me = structuredClone(me);
    await act(async () => rerender());
    expect(selects()).toBe(1);
    me = structuredClone(me);
    me.memberships[0].tenant_permissions = ["organization.view"];
    await act(async () => rerender());
    await waitFor(() => expect(selects()).toBe(2));
  });
});
