import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SchoolCampuses } from "@/components/trusts/school-campuses";
import { TrustCampuses } from "@/components/trusts/trust-campuses";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { CampusAssignment } from "@/lib/api/campus-assignments";
import type { Campus, Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const campus = (id: number, name: string): Campus => ({
  id, organization_id: 9001, campus_code: name.slice(0, 4).toUpperCase(), name, address_json: { city: "Pune" },
  status: "ACTIVE", created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", row_version: 1,
});
const asg = (id: number, school: number, campusId: number, starts: string, ends: string | null, status: "ACTIVE" | "CANCELLED" = "ACTIVE"): CampusAssignment => ({
  id, organization_id: 9001, school_id: school, campus_id: campusId, starts_on: starts, ends_on: ends, status,
  created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", row_version: 2,
});

let sets: { CURRENT: CampusAssignment[]; FUTURE: CampusAssignment[]; HISTORICAL: CampusAssignment[]; CANCELLED: CampusAssignment[] };
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
let failNext: { status: number; message: string } | null = null;
/** `null`: the caller may not read the School's academic setup. */
let configured: { patterns: unknown[]; shifts: unknown[] } | null = null;
const campuses = [campus(10, "Main Campus"), campus(11, "Shared Campus")];

function stubApi() {
  writes.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const [path, query = ""] = full.split("?");
    const q = new URLSearchParams(query);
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
        return reply(f.status, { code: "CONFLICT", message: f.message, details: null });
      }
      await new Promise((r) => setTimeout(r, 15));
      if (route.endsWith("/campuses")) return reply(201, campus(12, String(body.name)));
      return reply(route.endsWith("/campus-assignments") ? 201 : 200, asg(99, 5, Number(body.campus_id ?? 10), "2026-04-01", null));
    }
    if (/campus-assignments$/.test(route)) {
      const key = q.get("status") === "CANCELLED" ? "CANCELLED" : (q.get("timeframe") as keyof typeof sets);
      const sid = /^\/schools\/(\d+)\//.exec(route)?.[1];
      const items = (sets[key] ?? []).filter((a) => (!q.get("campus_id") || String(a.campus_id) === q.get("campus_id")) && (!sid || String(a.school_id) === sid));
      return reply(200, { items, total: items.length, limit: 100, offset: 0 });
    }
    if (/^\/schools\/\d+\/(working-patterns|shifts)$/.test(route)) {
      if (!configured) return reply(403, { code: "FORBIDDEN", message: "no", details: null });
      return reply(200, { items: route.endsWith("shifts") ? configured.shifts : configured.patterns });
    }
    if (route === "/campuses") return reply(200, { items: campuses, total: 2, limit: 100, offset: 0 });
    if (route === "/schools") return reply(200, { items: [{ id: 5, display_name: "Alpha School" }, { id: 6, display_name: "Beta School" }], total: 2, limit: 100, offset: 0 });
    if (/^\/schools\/\d+\/campuses$/.test(route)) return reply(200, { items: [campuses[0]], total: 1, limit: 25, offset: 0 });
    return reply(404, { code: "NOT_FOUND", message: "no route", details: null });
  });
}

function mount(ui: React.ReactElement, tenant: string[], school?: Record<string, string[]>) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = tenant;
  if (school) me.memberships[0].school_permissions = school;
  render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust: data.organizations[0] as Organization, reload: async () => {} }}>{ui}</TrustProvider>
    </SessionContext.Provider>,
  );
}

const dlg = () => screen.getByRole("dialog");
const MANAGER = { "5": ["campus.view", "campus.manage", "campus_assignment.manage"] };

beforeEach(() => {
  failNext = null;
  configured = null;
  sets = {
    CURRENT: [asg(1, 5, 10, "2026-01-01", null), asg(2, 5, 11, "2026-01-01", null), asg(3, 6, 11, "2026-01-01", null)],
    FUTURE: [asg(4, 5, 11, "2027-01-01", null)],
    HISTORICAL: [asg(5, 5, 10, "2025-01-01", "2025-12-31")],
    CANCELLED: [asg(6, 5, 10, "2026-06-01", null, "CANCELLED")],
  };
  stubApi();
});
afterEach(() => vi.unstubAllGlobals());

async function openAssignments() {
  await userEvent.click(await screen.findByRole("tab", { name: "Assignments and history" }));
}

describe("School assignments", () => {
  it("separates current, scheduled and history, with history read-only", async () => {
    mount(<SchoolCampuses schoolId={5} />, ["school.view"], MANAGER);
    await openAssignments();
    expect(await screen.findByRole("tab", { name: "Current (2)" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Scheduled (1)" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "History (2)" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /^End assignment/ })).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /^Cancel assignment/ })).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "History (2)" }));
    expect(screen.getByText("Ended")).toBeTruthy();
    expect(screen.getByText("Cancelled")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /End|Cancel assignment/ })).toBeNull();
    await userEvent.click(screen.getByRole("tab", { name: "Scheduled (1)" }));
    expect(screen.getByRole("button", { name: /^Cancel assignment/ })).toBeTruthy();
  });

  it("is view-only without the assignment permission", async () => {
    mount(<SchoolCampuses schoolId={5} />, ["school.view"], { "5": ["campus.view"] });
    await openAssignments();
    await screen.findByRole("tab", { name: "Current (2)" });
    expect(screen.queryByRole("button", { name: /Assign campus|Add new campus|^End|Cancel assignment/ })).toBeNull();
  });

  it("assigns an existing campus once, marking a shared one, with validation first", async () => {
    mount(<SchoolCampuses schoolId={5} />, ["school.view"], MANAGER);
    await openAssignments();
    await userEvent.click(await screen.findByRole("button", { name: "Assign campus" }));
    await userEvent.click(within(dlg()).getByRole("button", { name: "Assign campus" }));
    expect(within(dlg()).getByText("Choose the campus.")).toBeTruthy();
    expect(within(dlg()).getByText(/Enter the date the school starts/)).toBeTruthy();
    expect(writes).toHaveLength(0);
    await within(dlg()).findByRole("option", { name: /Shared Campus/ });
    await userEvent.selectOptions(within(dlg()).getByLabelText("Campus"), "11");
    expect(await within(dlg()).findByText(/already used by Beta School/)).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText("Starts on"), { target: { value: "2027-04-01" } });
    const submit = within(dlg()).getByRole("button", { name: "Assign campus" });
    fireEvent.click(submit);
    fireEvent.click(submit);
    await waitFor(() => expect(screen.getByText("Campus assigned.")).toBeTruthy());
    expect(writes).toEqual([{ method: "POST", path: "/schools/5/campus-assignments", body: { campus_id: 11, starts_on: "2027-04-01", ends_on: null } }]);
  });

  it("shows the server's refusal for an overlapping assignment", async () => {
    mount(<SchoolCampuses schoolId={5} />, ["school.view"], MANAGER);
    await openAssignments();
    await userEvent.click(await screen.findByRole("button", { name: "Assign campus" }));
    await within(dlg()).findByRole("option", { name: /Main Campus/ });
    await userEvent.selectOptions(within(dlg()).getByLabelText("Campus"), "10");
    fireEvent.change(within(dlg()).getByLabelText("Starts on"), { target: { value: "2026-02-01" } });
    failNext = { status: 409, message: "This school already uses this campus during that period." };
    await userEvent.click(within(dlg()).getByRole("button", { name: "Assign campus" }));
    expect(await within(dlg()).findByText(/already uses this campus during that period/)).toBeTruthy();
  });

  it("ends an assignment with its row version and reports a refusal", async () => {
    mount(<SchoolCampuses schoolId={5} />, ["school.view"], MANAGER);
    await openAssignments();
    await userEvent.click((await screen.findAllByRole("button", { name: /^End assignment Main Campus/ }))[0]);
    expect(within(dlg()).getByText(/campus record is not changed/)).toBeTruthy();
    await userEvent.click(within(dlg()).getByRole("button", { name: "End assignment" }));
    expect(within(dlg()).getByText("Enter the end date.")).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText("End date"), { target: { value: "2026-03-01" } });
    failNext = { status: 409, message: "An assignment cannot be ended in the past; coverage already in effect is preserved." };
    await userEvent.click(within(dlg()).getByRole("button", { name: "End assignment" }));
    expect(await within(dlg()).findByText(/cannot be ended in the past/)).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText("End date"), { target: { value: "2099-03-01" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "End assignment" }));
    await waitFor(() => expect(screen.getByText("Assignment ended.")).toBeTruthy());
    expect(writes[1]).toEqual({ method: "POST", path: "/schools/5/campus-assignments/1/end", body: { ends_on: "2099-03-01", expected_row_version: 2 } });
  });

  it("cancels a scheduled assignment, kept in history rather than deleted", async () => {
    mount(<SchoolCampuses schoolId={5} />, ["school.view"], MANAGER);
    await openAssignments();
    await userEvent.click(await screen.findByRole("tab", { name: "Scheduled (1)" }));
    await userEvent.click(screen.getByRole("button", { name: /^Cancel assignment/ }));
    expect(within(dlg()).getByText(/kept in the history as cancelled, not deleted/)).toBeTruthy();
    await userEvent.click(within(dlg()).getByRole("button", { name: "Cancel assignment" }));
    await waitFor(() => expect(screen.getByText("Assignment cancelled.")).toBeTruthy());
    expect(writes[0]).toEqual({ method: "POST", path: "/schools/5/campus-assignments/4/cancel", body: { expected_row_version: 2 } });
  });

  it("creates a new campus and its first assignment in one request", async () => {
    mount(<SchoolCampuses schoolId={5} />, ["school.view"], MANAGER);
    await openAssignments();
    await userEvent.click(await screen.findByRole("button", { name: "Add new campus" }));
    fireEvent.change(within(dlg()).getByLabelText("Campus name"), { target: { value: "Annex" } });
    fireEvent.change(within(dlg()).getByLabelText(/^Assignment starts on/), { target: { value: "2027-01-01" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create and assign" }));
    await waitFor(() => expect(screen.getByText("Campus created and assigned.")).toBeTruthy());
    expect(writes).toHaveLength(1);
    expect(writes[0]).toMatchObject({ method: "POST", path: "/schools/5/campuses", body: { name: "Annex", starts_on: "2027-01-01", ends_on: null } });
  });
});

describe("SCH-FE-027-R2 warning before an assignment is ended or cancelled", () => {
  const record = (assignment_id: number, over = {}) => ({ id: 1, assignment_id, status: "ACTIVE", effective_to: null, ...over });
  const open = async (name: RegExp) => {
    mount(<SchoolCampuses schoolId={5} />, ["school.view", "campus.view"], MANAGER);
    await openAssignments();
    await userEvent.click((await screen.findAllByRole("button", { name }))[0]);
    return dlg();
  };
  const general = /Any Campus working patterns and shifts set up under this assignment/;

  it("counts what is set up under the assignment, promising history is kept", async () => {
    configured = {
      patterns: [record(1), record(1, { status: "CANCELLED" }), record(2)],
      shifts: [record(1), record(1, { status: "DRAFT" }), record(1, { status: "RETIRED", effective_to: "2020-01-01" })],
    };
    const d = await open(/^End assignment Main Campus/);
    const warning = await within(d).findByText(/1 working pattern and 2 shifts are set up under this assignment/);
    expect(warning.textContent).toContain("kept as history, not deleted");
    expect(warning.textContent).toContain("configured again");
  });

  it("says nothing when nothing is set up under it", async () => {
    configured = { patterns: [record(2)], shifts: [] };
    const d = await open(/^End assignment Main Campus/);
    await waitFor(() => expect(within(d).queryByText(general)).toBeNull());
    expect(within(d).queryByText(/set up under this assignment/)).toBeNull();
  });

  it("warns in general terms when the caller cannot read the School's academic setup", async () => {
    const d = await open(/^End assignment Main Campus/);
    expect(await within(d).findByText(general)).toBeTruthy();
  });

  it("warns before a cancellation too, and keeping the assignment changes nothing", async () => {
    configured = { patterns: [record(4)], shifts: [] };
    mount(<SchoolCampuses schoolId={5} />, ["school.view", "campus.view"], MANAGER);
    await openAssignments();
    await userEvent.click(await screen.findByRole("tab", { name: /^Scheduled/ }));
    await userEvent.click(await screen.findByRole("button", { name: /^Cancel assignment/ }));
    expect(await within(dlg()).findByText(/1 working pattern is set up under this assignment/)).toBeTruthy();
    await userEvent.click(within(dlg()).getByRole("button", { name: "Keep assignment" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(writes).toHaveLength(0);
  });
});

describe("Trust assignment register", () => {
  it("shows every school, marks shared campuses and filters by school", async () => {
    mount(<TrustCampuses />, ["campus.view", "campus_assignment.manage", "school.view"]);
    await userEvent.click(await screen.findByRole("tab", { name: "School assignments" }));
    await screen.findByRole("tab", { name: "Current (3)" });
    expect(screen.getAllByText("Shared").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Assign campus" })).toBeTruthy();
    await userEvent.selectOptions(screen.getByLabelText("School"), "6");
    expect(await screen.findByRole("tab", { name: /Current/ })).toBeTruthy();
  });

  it("offers no management to a viewer", async () => {
    mount(<TrustCampuses />, ["campus.view"]);
    await userEvent.click(await screen.findByRole("tab", { name: "School assignments" }));
    await screen.findByRole("tab", { name: "Current (3)" });
    expect(screen.queryByRole("button", { name: /Assign campus|^End/ })).toBeNull();
  });
});
