import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { WorkspaceShell } from "@/components/platform/shell";
import { WorkspacePicker } from "@/components/workspace/picker";
import { WorkspaceSwitcher } from "@/components/workspace/switcher";
import { request, sessionState, workspaceContext, WORKSPACE_HEADER } from "@/lib/api/client";
import type { Workspace } from "@/lib/api/workspaces";
import { SessionContext } from "@/lib/session";
import { WorkspaceProvider, useWorkspace } from "@/lib/workspace";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const ws = (over: Partial<Workspace> & Pick<Workspace, "organization_id" | "workspace_type">): Workspace => ({
  organization_name: "Alpha Trust",
  organization_type: "TRUST",
  school_id: null,
  school_name: null,
  school_code: null,
  permissions: ["school.view"],
  ...over,
});
const TRUST_1 = ws({ organization_id: 1, workspace_type: "TRUST" });
const SCHOOL_1A = ws({ organization_id: 1, workspace_type: "SCHOOL", school_id: 11, school_name: "School A", school_code: "A" });
const SCHOOL_1B = ws({ organization_id: 1, workspace_type: "SCHOOL", school_id: 12, school_name: "School B", school_code: "B" });

type Handler = (method: string, path: string, body: unknown) => { status: number; body: unknown };
const sent: { method: string; path: string; headers: Record<string, string> }[] = [];
let tokenCount = 0;

function stubApi(list: Workspace[], select?: Handler) {
  sent.length = 0;
  tokenCount = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = url.replace(/^.*\/api\/v1/, "");
    const headers = (init?.headers ?? {}) as Record<string, string>;
    sent.push({ method, path, headers });
    const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
    if (path === "/auth/csrf")
      return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 77 });
    if (path === "/auth/workspaces") return reply(200, { workspaces: list, recommended_entry: "CHOICE" });
    if (path === "/auth/workspaces/select") {
      const body = JSON.parse(String(init.body)) as { organization_id: number; scope_type: string; school_id?: number };
      const custom = select?.(method, path, body);
      if (custom) return reply(custom.status, custom.body);
      const found = list.find(
        (w) => w.organization_id === body.organization_id && (w.school_id ?? undefined) === body.school_id,
      )!;
      tokenCount += 1;
      return reply(200, {
        context_token: `token-${tokenCount}`,
        organization_id: found.organization_id,
        scope_type: body.scope_type,
        school_id: found.school_id,
        expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        permissions: found.permissions,
      });
    }
    return reply(200, { items: [], total: 0, limit: 25, offset: 0 });
  });
}

function Harness({ operator = false }: { operator?: boolean }) {
  const data = createData();
  data.persona = operator ? "owner" : "superadmin";
  const me = meFor(data);
  return (
    <SessionContext.Provider
      value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}
    >
      <WorkspaceProvider>
        <Probe />
        <WorkspacePicker />
        <WorkspaceSwitcher />
      </WorkspaceProvider>
    </SessionContext.Provider>
  );
}

function Probe() {
  const { status } = useWorkspace();
  return <output data-testid="state">{status.state}</output>;
}

beforeEach(() => {
  navigation.pathname = "/dashboard";
  navigation.push.mockClear();
});

describe("API client workspace context", () => {
  it("does not touch requests while no institutional workspace is required", async () => {
    stubApi([]);
    await request("GET", "/organizations/1/schools");
    await request("GET", "/platform/organizations");
    expect(sent.map((s) => s.headers[WORKSPACE_HEADER])).toEqual([undefined, undefined]);
  });

  it("refuses to dispatch an organization request without its workspace context", async () => {
    stubApi([]);
    workspaceContext.require(true);
    const result = await request("GET", "/organizations/1/schools");
    expect(result).toMatchObject({ ok: false, code: "WORKSPACE_CONTEXT_REQUIRED" });
    expect(sent).toHaveLength(0);
  });

  it("attaches only the matching context and never to auth, platform or other organizations", async () => {
    stubApi([]);
    workspaceContext.require(true);
    workspaceContext.activate({ token: "tok", organizationId: 1, scopeType: "SCHOOL", schoolId: 11, permissions: ["school.view"] });
    await request("GET", "/organizations/1/schools?limit=2");
    await request("GET", "/auth/me");
    await request("GET", "/platform/organizations");
    const other = await request("GET", "/organizations/2/schools");
    expect(sent.map((s) => [s.path, s.headers[WORKSPACE_HEADER]])).toEqual([
      ["/organizations/1/schools?limit=2", "tok"],
      ["/auth/me", undefined],
      ["/platform/organizations", undefined],
    ]);
    expect(other).toMatchObject({ ok: false, code: "WORKSPACE_CONTEXT_REQUIRED" });
  });

  it("discards an answer that arrives after the workspace changed", async () => {
    stubApi([]);
    workspaceContext.require(true);
    workspaceContext.activate({ token: "a", organizationId: 1, scopeType: "SCHOOL", schoolId: 11, permissions: [] });
    const pending = request("GET", "/organizations/1/schools");
    workspaceContext.activate({ token: "b", organizationId: 1, scopeType: "SCHOOL", schoolId: 12, permissions: [] });
    expect(await pending).toMatchObject({ ok: false, code: "WORKSPACE_CHANGED" });
  });

  it("reports server context faults with safe wording", async () => {
    stubApi([]);
    vi.stubGlobal("fetch", async () =>
      new Response(JSON.stringify({ code: "WORKSPACE_CONTEXT_INVALID", message: "internal detail" }), { status: 403 }),
    );
    workspaceContext.require(true);
    workspaceContext.activate({ token: "a", organizationId: 1, scopeType: "TENANT", schoolId: null, permissions: [] });
    const fault = vi.fn();
    workspaceContext.onFault(fault);
    const result = await request("GET", "/organizations/1/schools");
    expect(fault).toHaveBeenCalledWith("WORKSPACE_CONTEXT_INVALID");
    expect(result).toMatchObject({ ok: false, message: expect.not.stringContaining("internal") });
  });

  it("forgets the context when the session ends", () => {
    workspaceContext.require(true);
    workspaceContext.activate({ token: "a", organizationId: 1, scopeType: "TENANT", schoolId: null, permissions: [] });
    sessionState.end();
    expect(workspaceContext.current()).toBeNull();
  });
});

describe("Workspace entry, choosing and switching", () => {
  it("enters a single workspace directly, with no picker and no switcher", async () => {
    stubApi([TRUST_1]);
    render(<Harness />);
    await waitFor(() => expect(screen.getByTestId("state").textContent).toBe("ready"));
    expect(screen.queryByTestId("workspace-picker")).toBeNull();
    expect(screen.queryByTestId("workspace-switcher")).toBeNull();
    expect(screen.getByTestId("workspace-identity").textContent).toContain("Alpha Trust");
    expect(sent.filter((s) => s.path === "/auth/workspaces/select")).toHaveLength(1);
    expect(workspaceContext.current()).toMatchObject({ organizationId: 1, scopeType: "TENANT" });
  });

  it("asks the person to choose among several, selecting nothing until they do", async () => {
    stubApi([TRUST_1, SCHOOL_1A, SCHOOL_1B]);
    render(<Harness />);
    const picker = await screen.findByTestId("workspace-picker");
    expect(within(picker).getByRole("button", { name: "Work in School A" })).toBeTruthy();
    expect(within(picker).getByRole("button", { name: "Work in Alpha Trust (Trust-wide)" })).toBeTruthy();
    expect(sent.filter((s) => s.path === "/auth/workspaces/select")).toHaveLength(0);
    expect(workspaceContext.current()).toBeNull();

    await userEvent.click(within(picker).getByRole("button", { name: "Work in School A" }));
    await waitFor(() => expect(screen.getByTestId("state").textContent).toBe("ready"));
    expect(workspaceContext.current()).toMatchObject({ scopeType: "SCHOOL", schoolId: 11 });
    expect(navigation.push).toHaveBeenCalledWith("/dashboard");
    const select = sent.find((s) => s.path === "/auth/workspaces/select")!;
    expect(select).toBeTruthy();
  });

  it("finds the workspace again from an address that names one, and stores nothing in the browser", async () => {
    navigation.pathname = "/trusts/1/schools/12/campuses";
    stubApi([TRUST_1, SCHOOL_1A, SCHOOL_1B]);
    render(<Harness />);
    await waitFor(() => expect(screen.getByTestId("state").textContent).toBe("ready"));
    expect(workspaceContext.current()).toMatchObject({ scopeType: "SCHOOL", schoolId: 12 });
    expect(window.sessionStorage.length + window.localStorage.length).toBe(0);
    expect(screen.queryByTestId("workspace-picker")).toBeNull();
  });

  it("switches workspace through the server and replaces the previous context", async () => {
    stubApi([TRUST_1, SCHOOL_1A]);
    render(<Harness />);
    await userEvent.click(await screen.findByRole("button", { name: "Work in School A" }));
    const switcher = await screen.findByTestId("workspace-switcher");
    const before = workspaceContext.current()!;
    await act(async () => {
      await userEvent.selectOptions(switcher, "TRUST:1:0");
    });
    await waitFor(() => expect(workspaceContext.current()?.scopeType).toBe("TENANT"));
    expect(workspaceContext.current()!.epoch).toBeGreaterThan(before.epoch);
    expect(sent.filter((s) => s.path === "/auth/workspaces/select")).toHaveLength(2);
  });

  it("respects a refusal: no context is kept and the person must choose again", async () => {
    stubApi([TRUST_1, SCHOOL_1A], () => ({ status: 403, body: { code: "ACCESS_DENIED", message: "Not permitted." } }));
    render(<Harness />);
    await userEvent.click(await screen.findByRole("button", { name: "Work in School A" }));
    await screen.findByText(/no longer have access to that workspace/i);
    expect(workspaceContext.current()).toBeNull();
    expect(screen.getByTestId("state").textContent).toBe("choose");
    expect(within(screen.getByTestId("workspace-picker")).queryByRole("button", { name: "Work in School A" })).toBeNull();
  });

  it("tells a person with no workspaces, without trying to select one", async () => {
    stubApi([]);
    render(<Harness />);
    expect(await screen.findByTestId("workspace-empty")).toBeTruthy();
    expect(workspaceContext.current()).toBeNull();
  });

  it("asks again when the server reports the context invalid", async () => {
    stubApi([TRUST_1, SCHOOL_1A]);
    render(<Harness />);
    await userEvent.click(await screen.findByRole("button", { name: "Work in School A" }));
    await waitFor(() => expect(screen.getByTestId("state").textContent).toBe("ready"));
    vi.stubGlobal("fetch", async (url: string) =>
      String(url).endsWith("/auth/workspaces")
        ? new Response(JSON.stringify({ workspaces: [TRUST_1, SCHOOL_1A], recommended_entry: "CHOICE" }), { status: 200 })
        : new Response(JSON.stringify({ code: "WORKSPACE_CONTEXT_INVALID", message: "x" }), { status: 403 }),
    );
    await act(async () => {
      await request("GET", "/organizations/1/schools");
    });
    await waitFor(() => expect(screen.getByTestId("state").textContent).toBe("choose"));
    expect(workspaceContext.current()).toBeNull();
  });

  it("never switches the institutional context on for a Platform Operator", async () => {
    stubApi([TRUST_1]);
    render(<Harness operator />);
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(screen.getByTestId("state").textContent).toBe("idle");
    expect(sent.filter((s) => s.path.startsWith("/auth/workspaces"))).toHaveLength(0);
    expect(workspaceContext.isRequired()).toBe(false);
  });

  it("keeps the shell chrome free of a switcher outside a workspace provider", () => {
    render(
      <SessionContext.Provider value={{ status: { state: "loading" }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "x" } }) }}>
        <WorkspaceShell subtitle="s" topNav={[]} sideSections={[]} sidebarLabel="n" testId="t">x</WorkspaceShell>
      </SessionContext.Provider>,
    );
    expect(screen.queryByTestId("workspace-identity")).toBeNull();
  });
});
