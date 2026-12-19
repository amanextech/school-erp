/**
 * RISK-010: page content in the institutional shell is mounted once per identity and
 * workspace. Initialization must not rebuild it; a change of person or workspace must.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useEffect, useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { WorkspaceHost } from "@/components/dashboard/workspace-host";
import { sessionState, workspaceContext } from "@/lib/api/client";
import type { Workspace } from "@/lib/api/workspaces";
import { SessionContext, type SessionStatus } from "@/lib/session";
import { useWorkspace, WorkspaceProvider } from "@/lib/workspace";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);
// Its own requests are not part of what is tested here.
vi.mock("@/components/legal/legal-status-banner", () => ({ LegalStatusBanner: () => null }));

const data = createData();
data.persona = "superadmin";
const me = meFor(data);
const organization = me.memberships[0].organization_id;

const workspace = (school_id: number | null): Workspace => ({
  organization_id: organization,
  organization_name: "Alpha Trust",
  organization_type: "TRUST",
  workspace_type: school_id === null ? "TRUST" : "SCHOOL",
  school_id,
  school_name: school_id === null ? null : "School A",
  school_code: school_id === null ? null : "A",
  permissions: ["school.view"],
});

let release: () => void = () => {};
let tokens = 0;

beforeEach(() => {
  tokens = 0;
  sessionState.reset();
  workspaceContext.clear();
  navigation.pathname = "/account/security";
  const held = new Promise<void>((resolve) => (release = resolve));
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = url.replace(/^.*\/api\/v1/, "");
    const reply = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
    if (path === "/auth/csrf")
      return reply({ csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply({ id: me.session.id });
    if (path === "/auth/workspaces") {
      await held;
      return reply({ workspaces: [workspace(null)], recommended_entry: "DIRECT" });
    }
    if (path === "/auth/workspaces/select") {
      const body = JSON.parse(String(init.body)) as { scope_type: string; school_id?: number };
      tokens += 1;
      return reply({
        context_token: `token-${tokens}`,
        organization_id: organization,
        scope_type: body.scope_type,
        school_id: body.school_id ?? null,
        expires_at: new Date(Date.now() + 3_600_000).toISOString(),
        permissions: ["school.view"],
      });
    }
    return reply({ items: [], total: 0, limit: 25, offset: 0 });
  });
});

let controls: ReturnType<typeof useWorkspace>;

function Page() {
  const workspaces = useWorkspace();
  useEffect(() => {
    controls = workspaces;
  });
  const [typed, setTyped] = useState("");
  return (
    <>
      <input aria-label="Draft" value={typed} onChange={(e) => setTyped(e.target.value)} />
      <output data-testid="workspace">{workspaces.status.state}</output>
    </>
  );
}

function tree(status: SessionStatus) {
  return (
    <SessionContext.Provider
      value={{ status, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}
    >
      <WorkspaceProvider>
        <WorkspaceHost>
          <Page />
        </WorkspaceHost>
      </WorkspaceProvider>
    </SessionContext.Provider>
  );
}

const ready: SessionStatus = { state: "ready", me };
const draft = () => screen.getByRole("textbox", { name: "Draft" });

async function enterWorkspace() {
  release();
  await waitFor(() => expect(screen.getByTestId("workspace").textContent).toBe("ready"));
}

describe("WorkspaceHost keeps page state through initialization only", () => {
  it("does not mount page content before the person is known", () => {
    render(tree({ state: "loading" }));
    expect(screen.queryByRole("textbox", { name: "Draft" })).toBeNull();
  });

  it("keeps what was typed while the workspace was still being entered", async () => {
    render(tree(ready));
    await userEvent.type(draft(), "typed early");
    await enterWorkspace();
    expect(draft()).toHaveProperty("value", "typed early");
  });

  it("discards it when the person switches workspace", async () => {
    render(tree(ready));
    await enterWorkspace();
    await userEvent.type(draft(), "for the Trust");
    await act(async () => {
      await controls.choose(workspace(11));
    });
    expect(draft()).toHaveProperty("value", "");
  });

  it("discards it when the workspace is withdrawn", async () => {
    render(tree(ready));
    await enterWorkspace();
    await userEvent.type(draft(), "for the Trust");
    act(() => workspaceContext.clear());
    expect(draft()).toHaveProperty("value", "");
  });

  it("discards it when a different person is signed in", async () => {
    const view = render(tree(ready));
    await enterWorkspace();
    await userEvent.type(draft(), "mine");
    view.rerender(tree({ state: "ready", me: { ...me, user: { ...me.user, id: me.user.id + 1 } } }));
    expect(draft()).toHaveProperty("value", "");
  });

  it("removes the page on sign-out", async () => {
    const view = render(tree(ready));
    await enterWorkspace();
    view.rerender(tree({ state: "signed_out", byUser: true }));
    expect(screen.queryByRole("textbox", { name: "Draft" })).toBeNull();
  });
});
