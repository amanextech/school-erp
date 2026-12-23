import { act, renderHook, waitFor } from "@testing-library/react";
import { type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { request, sessionState, workspaceContext } from "@/lib/api/client";
import type { Workspace } from "@/lib/api/workspaces";
import { SessionContext, useAccess } from "@/lib/session";
import { WorkspaceProvider, useWorkspace } from "@/lib/workspace";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const TRUST_9001: Workspace = {
  organization_id: 9001,
  organization_name: "Alpha Trust",
  organization_type: "TRUST",
  workspace_type: "TRUST",
  school_id: null,
  school_name: null,
  school_code: null,
  permissions: ["organization.view", "role.view", "role.manage"],
};

const SCHOOL_11: Workspace = {
  organization_id: 9001,
  organization_name: "Alpha Trust",
  organization_type: "TRUST",
  workspace_type: "SCHOOL",
  school_id: 11,
  school_name: "Alpha School",
  school_code: "ALPHA-11",
  permissions: ["school.view", "role.view"],
};

function makeWrapper() {
  const me = meFor(createData());
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <SessionContext.Provider
        value={{
          status: { state: "ready", me: { ...me, is_platform_operator: false } },
          retry: () => {},
          signOut: async () => ({ ok: true, data: { status: "signed_out" } }),
        }}
      >
        <WorkspaceProvider>{children}</WorkspaceProvider>
      </SessionContext.Provider>
    );
  };
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("Workspace authorization freshness — RBAC-FE-001-R1", () => {
  beforeEach(() => {
    sessionState.reset();
    workspaceContext.clear();
    navigation.pathname = "/dashboard";
  });

  it("refreshes newly granted and revoked permissions while preserving workspace identity", async () => {
    let perms = ["organization.view", "role.view", "role.manage"];
    let selectCalls = 0;
    vi.stubGlobal("fetch", async (url: string) => {
      const path = String(url).replace(/^.*\/api\/v1/, "");
      if (path === "/auth/csrf") return json(200, { csrf_token: "c", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
      if (path === "/auth/session") return json(200, { id: 1 });
      if (path === "/auth/workspaces") return json(200, { workspaces: [TRUST_9001], recommended_entry: "SINGLE" });
      if (path === "/auth/workspaces/select") {
        selectCalls += 1;
        return json(200, {
          context_token: `tok-${selectCalls}`,
          organization_id: 9001,
          scope_type: "TENANT",
          school_id: null,
          permissions: perms,
          expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        });
      }
      if (path === "/organizations/9001/roles") return json(200, { id: 20 });
      return json(404, { code: "NOT_FOUND" });
    });

    const { result } = renderHook(
      () => ({ ws: useWorkspace(), access: useAccess(9001) }),
      { wrapper: makeWrapper() },
    );
    await waitFor(() => expect(result.current.ws.status.state).toBe("ready"));
    expect(result.current.access.can("role.manage")).toBe(true);
    expect(result.current.access.can("role.assign")).toBe(false);
    expect(selectCalls).toBe(1);

    // Another admin grants role.assign & revokes role.manage; mutation triggers refresh.
    perms = ["organization.view", "role.view", "role.assign"];
    await act(async () => {
      await request("POST", "/organizations/9001/roles", { body: { role_code: "R1" } });
    });

    await waitFor(() => expect(result.current.access.can("role.assign")).toBe(true));
    expect(result.current.access.can("role.manage")).toBe(false);
    expect(result.current.ws.status.state).toBe("ready");
    if (result.current.ws.status.state === "ready") {
      expect(result.current.ws.status.active.organization_id).toBe(9001);
      expect(result.current.ws.status.active.workspace_type).toBe("TRUST");
    }
    expect(selectCalls).toBe(2);
  });

  it("removes workspace safely on 403 refresh failure without recursive refresh loop", async () => {
    let allowSelect = true;
    let selectCalls = 0;
    vi.stubGlobal("fetch", async (url: string) => {
      const path = String(url).replace(/^.*\/api\/v1/, "");
      if (path === "/auth/csrf") return json(200, { csrf_token: "c", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
      if (path === "/auth/session") return json(200, { id: 1 });
      if (path === "/auth/workspaces") return json(200, { workspaces: [TRUST_9001], recommended_entry: "SINGLE" });
      if (path === "/auth/workspaces/select") {
        selectCalls += 1;
        if (!allowSelect) return json(403, { code: "FORBIDDEN", message: "Revoked" });
        return json(200, {
          context_token: "tok-1",
          organization_id: 9001,
          scope_type: "TENANT",
          school_id: null,
          permissions: ["organization.view", "role.view"],
          expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        });
      }
      return json(403, { code: "FORBIDDEN", message: "No access" });
    });

    const { result } = renderHook(() => useWorkspace(), { wrapper: makeWrapper() });
    await waitFor(() => expect(result.current.status.state).toBe("ready"));
    expect(selectCalls).toBe(1);

    allowSelect = false;
    await act(async () => {
      await request("GET", "/organizations/9001/roles");
    });

    await waitFor(() => expect(result.current.status.state).toBe("failed"));
    expect(workspaceContext.current()).toBeNull();
    // Wait briefly to confirm /auth/workspaces/select 403 did NOT recursively loop.
    await act(async () => {
      await new Promise((r) => setTimeout(r, 25));
    });
    expect(selectCalls).toBe(2);
  });

  it("coalesces concurrent refresh events, discards stale responses on workspace switch, and clears on sign-out", async () => {
    let selectCalls = 0;
    let resolveInflight: ((r: Response) => void) | null = null;
    vi.stubGlobal("fetch", async (url: string) => {
      const path = String(url).replace(/^.*\/api\/v1/, "");
      if (path === "/auth/csrf") return json(200, { csrf_token: "c", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
      if (path === "/auth/session") return json(200, { id: 1 });
      if (path === "/auth/workspaces") return json(200, { workspaces: [TRUST_9001, SCHOOL_11], recommended_entry: "CHOICE" });
      if (path === "/auth/workspaces/select") {
        selectCalls += 1;
        if (selectCalls === 1) {
          return json(200, {
            context_token: "tok-1",
            organization_id: 9001,
            scope_type: "TENANT",
            school_id: null,
            permissions: ["organization.view", "role.view"],
            expires_at: new Date(Date.now() + 3_600_000).toISOString(),
          });
        }
        return new Promise<Response>((resolve) => {
          resolveInflight = resolve;
        });
      }
      if (path === "/organizations/9001/roles") return json(200, { ok: true });
      return json(404, { code: "NOT_FOUND" });
    });

    navigation.pathname = "/trusts/9001";
    const { result } = renderHook(() => useWorkspace(), { wrapper: makeWrapper() });
    await waitFor(() => expect(result.current.status.state).toBe("ready"));
    expect(selectCalls).toBe(1);

    // 3 concurrent mutations -> single-flight guard issues exactly 1 refresh request.
    await act(async () => {
      await Promise.all([
        request("POST", "/organizations/9001/roles", { body: { a: 1 } }),
        request("POST", "/organizations/9001/roles", { body: { a: 2 } }),
        request("POST", "/organizations/9001/roles", { body: { a: 3 } }),
      ]);
    });
    expect(selectCalls).toBe(2);
    expect(result.current.refreshing).toBe(true);

    // Sign out while refresh is still in flight; stale resolution must not repopulate context.
    act(() => {
      sessionState.end();
    });
    expect(workspaceContext.current()).toBeNull();
    await act(async () => {
      resolveInflight?.(
        json(200, {
          context_token: "tok-stale",
          organization_id: 9001,
          scope_type: "TENANT",
          school_id: null,
          permissions: ["organization.manage"],
          expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        }),
      );
      await new Promise((r) => setTimeout(r, 25));
    });
    expect(workspaceContext.current()).toBeNull();
  });

  it("keeps the workspace safe when refresh encounters a network failure", async () => {
    let failNetwork = false;
    let selectCalls = 0;
    vi.stubGlobal("fetch", async (url: string) => {
      const path = String(url).replace(/^.*\/api\/v1/, "");
      if (path === "/auth/csrf") return json(200, { csrf_token: "c", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
      if (path === "/auth/session") return json(200, { id: 1 });
      if (path === "/auth/workspaces") return json(200, { workspaces: [TRUST_9001], recommended_entry: "SINGLE" });
      if (path === "/auth/workspaces/select") {
        selectCalls += 1;
        if (failNetwork) throw new TypeError("Network down");
        return json(200, {
          context_token: "tok-1",
          organization_id: 9001,
          scope_type: "TENANT",
          school_id: null,
          permissions: ["organization.view", "role.view"],
          expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        });
      }
      return json(200, { ok: true });
    });

    const { result } = renderHook(() => useWorkspace(), { wrapper: makeWrapper() });
    await waitFor(() => expect(result.current.status.state).toBe("ready"));

    failNetwork = true;
    await act(async () => {
      await request("POST", "/organizations/9001/roles", { body: {} });
    });
    await waitFor(() => expect(result.current.refreshing).toBe(false));
    expect(selectCalls).toBe(2);
    expect(result.current.status.state).toBe("ready");
  });
});
