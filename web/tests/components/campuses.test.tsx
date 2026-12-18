import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SchoolCampuses } from "@/components/trusts/school-campuses";
import { TrustCampuses } from "@/components/trusts/trust-campuses";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Campus, Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const campus = (over: Partial<Campus> = {}): Campus => ({
  id: 10, organization_id: 9001, campus_code: "MAIN", name: "Main Campus", address_json: { city: "Bengaluru", landmark: "Near park" },
  status: "ACTIVE", created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", row_version: 3, ...over,
});

let campuses: Campus[];
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
let failNext: { status: number; code: string; message: string } | null = null;

function stubApi() {
  writes.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const path = full.split("?")[0];
    const reply = (status: number, b: unknown) => new Response(JSON.stringify(b), { status });
    if (path === "/auth/csrf") return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    const route = path.replace(/^\/organizations\/\d+/, "");
    if (method !== "GET") {
      const body = JSON.parse(String(init.body));
      writes.push({ method, path: route, body });
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: f.code, message: f.message, details: null });
      }
      await new Promise((r) => setTimeout(r, 20));
      if (method === "POST") return reply(201, campus({ id: 11, name: String(body.name), campus_code: (body.campus_code as string | null) ?? null, address_json: (body.address as Record<string, unknown>) ?? null, row_version: 1 }));
      return reply(200, campus({ ...(body as Partial<Campus>), name: String(body.name ?? "Main Campus"), status: (body.status as Campus["status"]) ?? "ACTIVE", address_json: (body.address as Record<string, unknown>) ?? campuses[0].address_json, row_version: 4 }));
    }
    if (route === "/campuses") {
      const status = new URLSearchParams(full.split("?")[1]).get("status");
      const items = status ? campuses.filter((c) => c.status === status) : campuses;
      return reply(200, { items, total: items.length, limit: 20, offset: 0 });
    }
    if (/^\/campuses\/\d+$/.test(route)) return reply(200, campuses.find((c) => `/campuses/${c.id}` === route) ?? campuses[0]);
    if (route === "/campus-assignments") return reply(200, { items: [{ id: 1, organization_id: 9001, school_id: 5, campus_id: 10, starts_on: "2026-04-01", ends_on: null, status: "ACTIVE", created_at: "2026-04-01T00:00:00Z", updated_at: "2026-04-01T00:00:00Z", row_version: 1 }], total: 1, limit: 100, offset: 0 });
    if (route === "/schools") return reply(200, { items: [{ id: 5, display_name: "Alpha School" }], total: 1, limit: 100, offset: 0 });
    if (route.endsWith("/campuses") && route.startsWith("/schools/")) return reply(200, { items: campuses, total: campuses.length, limit: 25, offset: 0 });
    if (/^\/schools\/\d+\/campuses\/\d+$/.test(route)) return reply(200, campuses[0]);
    return reply(404, { code: "NOT_FOUND", message: "no route", details: null });
  });
}

function mount(ui: React.ReactElement, tenant: string[], schoolPermissions?: Record<string, string[]>) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = tenant;
  if (schoolPermissions) me.memberships[0].school_permissions = schoolPermissions;
  render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust: data.organizations[0] as Organization, reload: async () => {} }}>{ui}</TrustProvider>
    </SessionContext.Provider>,
  );
}

const dlg = () => screen.getByRole("dialog");
const MANAGE = ["campus.view", "campus.manage"];

beforeEach(() => {
  campuses = [campus()];
  failNext = null;
  stubApi();
});
afterEach(() => vi.unstubAllGlobals());

describe("Trust campus register", () => {
  it("lists campuses and shows the read-only view without management controls", async () => {
    mount(<TrustCampuses />, ["campus.view"]);
    expect(await screen.findByText("Main Campus")).toBeTruthy();
    expect(screen.getByText("Bengaluru, Near park")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Add campus/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "View Main Campus" }));
    expect(await screen.findByText("Campus Details — Main Campus")).toBeTruthy();
    expect(await screen.findByText("Alpha School")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Edit campus|Deactivate/ })).toBeNull();
  });

  it("shows an empty state with an authorized create action", async () => {
    campuses = [];
    mount(<TrustCampuses />, MANAGE);
    expect(await screen.findByText("No campuses yet")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Add campus" }).length).toBeGreaterThan(0);
  });

  it("validates, then creates a campus once even when submitted twice", async () => {
    campuses = [];
    mount(<TrustCampuses />, MANAGE);
    await screen.findByText("No campuses yet");
    await userEvent.click(screen.getAllByRole("button", { name: "Add campus" })[0]);
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create campus" }));
    expect(within(dlg()).getByText("Enter the campus name.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    fireEvent.change(within(dlg()).getByLabelText("Campus name"), { target: { value: "North Campus" } });
    fireEvent.change(within(dlg()).getByLabelText(/Campus code/), { target: { value: "NORTH" } });
    fireEvent.change(within(dlg()).getByLabelText(/^City/), { target: { value: "Pune" } });
    const submit = within(dlg()).getByRole("button", { name: "Create campus" });
    fireEvent.click(submit);
    fireEvent.click(submit);
    await waitFor(() => expect(screen.getByText("Campus created.")).toBeTruthy());
    expect(writes).toHaveLength(1);
    expect(writes[0]).toMatchObject({ method: "POST", path: "/campuses", body: { name: "North Campus", campus_code: "NORTH", address: { city: "Pune" } } });
  });

  it("shows a duplicate-code refusal from the server and keeps the form open", async () => {
    mount(<TrustCampuses />, MANAGE);
    await screen.findByText("Main Campus");
    await userEvent.click(screen.getAllByRole("button", { name: "Add campus" })[0]);
    fireEvent.change(within(dlg()).getByLabelText("Campus name"), { target: { value: "Copy" } });
    failNext = { status: 409, code: "CONFLICT", message: "That campus code is already used in this Trust." };
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create campus" }));
    expect(await within(dlg()).findByText(/already used in this Trust/)).toBeTruthy();
  });

  it("amends a campus with its row version and keeps address keys it does not edit", async () => {
    mount(<TrustCampuses />, MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "View Main Campus" }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit campus" }));
    fireEvent.change(within(dlg()).getByLabelText("Campus name"), { target: { value: "Main Campus East" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ method: "PATCH", path: "/campuses/10", body: { expected_row_version: 3, name: "Main Campus East", address: { city: "Bengaluru", landmark: "Near park" } } });
    expect(await screen.findByText("Campus updated.")).toBeTruthy();
    expect(writes[0].path).not.toMatch(/assignment/);
  });

  it("confirms deactivation, sends only the status, and reports a server refusal", async () => {
    mount(<TrustCampuses />, MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "View Main Campus" }));
    await userEvent.click(await screen.findByRole("button", { name: "Deactivate" }));
    expect(within(dlg()).getByText(/Existing assignments and history are kept/)).toBeTruthy();
    failNext = { status: 409, code: "CONFLICT", message: "The campus has active school assignments." };
    await userEvent.click(within(dlg()).getByRole("button", { name: "Deactivate campus" }));
    expect(await within(dlg()).findByText(/active school assignments/)).toBeTruthy();
    await userEvent.click(within(dlg()).getByRole("button", { name: "Deactivate campus" }));
    await waitFor(() => expect(screen.getByText("Campus deactivated.")).toBeTruthy());
    expect(writes[1].body).toEqual({ expected_row_version: 3, status: "INACTIVE" });
  });
});

describe("School campuses", () => {
  it("lets a school manager amend but not change lifecycle", async () => {
    mount(<SchoolCampuses schoolId={5} />, ["school.view"], { "5": ["campus.view", "campus.manage"] });
    await userEvent.click(await screen.findByRole("button", { name: "View details" }));
    expect(await screen.findByRole("button", { name: "Edit campus" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Deactivate|Activate/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Add campus/ })).toBeNull();
  });

  it("is read-only for a school viewer", async () => {
    mount(<SchoolCampuses schoolId={5} />, ["school.view"], { "5": ["campus.view"] });
    await userEvent.click(await screen.findByRole("button", { name: "View details" }));
    expect(await screen.findByText("Campus Details — Main Campus")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Edit campus|Deactivate/ })).toBeNull();
  });
});
