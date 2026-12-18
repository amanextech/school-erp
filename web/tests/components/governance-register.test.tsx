import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { GovernanceRegister } from "@/components/trusts/governance-register";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Appointment, Body, GovMember } from "@/lib/api/governance-register";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const OPTIONS = {
  body_types: ["BOARD_OF_TRUSTEES", "MANAGING_COMMITTEE"],
  suggested_designations: ["Trustee", "Chairperson"],
  cessation_kinds: ["RESIGNED", "REMOVED", "TENURE_COMPLETED"],
  tenure_states: ["CURRENT", "FUTURE", "PAST", "CANCELLED"],
};
const body = (over: Partial<Body> = {}): Body => ({
  id: 3, organization_id: 9001, body_code: "BOT", name: "Board of Trustees", body_type: "BOARD_OF_TRUSTEES",
  description: null, established_on: null, status: "ACTIVE", row_version: 1, ...over,
});
const person = (over: Partial<GovMember> = {}): GovMember => ({
  id: 4, organization_id: 9001, person_type: "EXTERNAL_PERSON", full_name: "Asha Synthetic", contact_email: null,
  contact_phone: null, occupation: "Teacher", correspondence_address: null, notes: null, membership_id: null,
  status: "ACTIVE", row_version: 1, ...over,
});
const appt = (over: Partial<Appointment> = {}): Appointment => ({
  id: 6, organization_id: 9001, body_id: 3, person_id: 4, designation: "Trustee", is_office_bearer: false,
  is_authorized_representative: false, representation_purpose: null, appointed_on: "2026-01-01",
  effective_from: "2026-01-01", effective_to: null, planned_effective_to: null, tenure_label: null,
  appointment_reference: null, notes: null, status: "ACTIVE", tenure_state: "CURRENT", cessation_kind: null,
  end_reason: null, row_version: 1, ...over,
});

type World = { bodies: Body[]; members: GovMember[]; appointments: Appointment[] };
let world: World;
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
const reads: string[] = [];
let failNext: { status: number; message: string } | null = null;

function stubApi() {
  writes.length = 0;
  reads.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const path = full.split("?")[0];
    const reply = (status: number, b: unknown) => new Response(JSON.stringify(b), { status });
    if (path === "/auth/csrf")
      return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    if (/^\/organizations\/\d+\/members$/.test(path))
      return reply(200, {
        items: [{ membership_id: 77, organization_id: 9001, user_id: 9, login_email: "staff@example.test", membership_status: "ACTIVE", account_status: "ACTIVE", joined_at: null, revoked_at: null, created_at: "", updated_at: "", row_version: 1 }],
        total: 1, limit: 100, offset: 0,
      });
    const route = path.replace(/^\/organizations\/\d+\/governance-register/, "");
    if (method !== "GET") {
      writes.push({ method, path: route, body: JSON.parse(String(init.body)) });
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: "X", message: f.message, details: null });
      }
      await new Promise((r) => setTimeout(r, 20));
      return reply(route === "/members" || route === "/bodies" || route === "/appointments" ? 201 : 200, route.startsWith("/bodies") ? world.bodies[0] ?? body() : route.startsWith("/members") ? person() : appt());
    }
    reads.push(full);
    if (route === "/options") return reply(200, OPTIONS);
    if (route === "/bodies") return reply(200, { items: world.bodies });
    if (route === "/members") return reply(200, { items: world.members });
    if (route === "/overview")
      return reply(200, {
        today: "2026-12-17", as_of: "2026-12-17",
        bodies: world.bodies.map((b) => ({ body: b, appointments: world.appointments.filter((a) => a.body_id === b.id && a.tenure_state === "CURRENT") })),
      });
    if (route === "/appointments") {
      const q = new URL(url, "http://x").searchParams;
      let items = world.appointments;
      if (q.get("state")) items = items.filter((a) => a.tenure_state === q.get("state"));
      if (q.get("representatives_only")) items = items.filter((a) => a.is_authorized_representative);
      return reply(200, { as_of: null, items });
    }
    return reply(404, { code: "NOT_FOUND", message: "no route", details: null });
  });
}

function mount(permissions: string[]) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = permissions;
  render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust: data.organizations[0] as Organization, reload: async () => {} }}>
        <GovernanceRegister />
      </TrustProvider>
    </SessionContext.Provider>,
  );
}

const MANAGE = ["trust_governance.view", "trust_governance.manage", "membership.view"];
const VIEW = ["trust_governance.view"];
const tab = (name: string) => screen.findByRole("tab", { name });
const dlg = () => screen.getByRole("dialog");

beforeEach(() => {
  world = { bodies: [body()], members: [person()], appointments: [appt()] };
  failNext = null;
  stubApi();
});

describe("Governing bodies", () => {
  it("shows an empty state with a create action only to managers", async () => {
    world.bodies = [];
    mount(MANAGE);
    expect(await screen.findByText("No governing bodies yet")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Add governing body" }).length).toBeGreaterThan(0);
  });

  it("offers no management action to a view-only user", async () => {
    mount(VIEW);
    expect(await screen.findByText("Board of Trustees")).toBeTruthy();
    expect(screen.queryAllByRole("button").filter((b) => /add|edit|retire|appoint/i.test(b.textContent ?? ""))).toHaveLength(0);
    expect(screen.getByText(/Changing it needs the governance management permission/)).toBeTruthy();
  });

  it("creates a body", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Add governing body" }));
    await userEvent.type(within(dlg()).getByLabelText("Code"), "MC");
    await userEvent.type(within(dlg()).getByLabelText("Name"), "Managing Committee");
    await userEvent.selectOptions(within(dlg()).getByLabelText("Type"), "MANAGING_COMMITTEE");
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create body" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ method: "POST", path: "/bodies", body: { body_code: "MC", name: "Managing Committee", body_type: "MANAGING_COMMITTEE" } });
  });

  it("explains retirement and shows the server refusal without ending anything", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Retire" }));
    expect(within(dlg()).getByText(/Nothing is ended automatically/)).toBeTruthy();
    failNext = { status: 409, message: "The body has a current or future appointment." };
    await userEvent.click(within(dlg()).getByRole("button", { name: "Retire governing body" }));
    expect(await screen.findByText("The body has a current or future appointment.")).toBeTruthy();
    expect(writes.map((w) => w.path)).toEqual(["/bodies/3/retire"]);
  });
});

describe("Members", () => {
  it("records a member with no application link by default and says no access is created", async () => {
    mount(MANAGE);
    await userEvent.click(await tab("Governance Members"));
    expect(await screen.findByText(/does not create a sign-in account, an organization membership, a role or any permission/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Add member" }));
    await userEvent.type(within(dlg()).getByLabelText("Full name"), "Ravi Synthetic");
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record member" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ full_name: "Ravi Synthetic", membership_id: null });
  });

  it("links to an existing application user only when chosen, and says it grants nothing", async () => {
    mount(MANAGE);
    await userEvent.click(await tab("Governance Members"));
    await userEvent.click(await screen.findByRole("button", { name: "Add member" }));
    await userEvent.type(within(dlg()).getByLabelText("Full name"), "Linked Person");
    const select = await within(dlg()).findByLabelText(/Link to an existing application user/);
    expect(within(dlg()).getByText(/does not change that user’s access/)).toBeTruthy();
    await userEvent.selectOptions(select, "77");
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record member" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body.membership_id).toBe(77);
  });

  it("validates a malformed email without sending", async () => {
    mount(MANAGE);
    await userEvent.click(await tab("Governance Members"));
    await userEvent.click(await screen.findByRole("button", { name: "Add member" }));
    await userEvent.type(within(dlg()).getByLabelText("Full name"), "X");
    await userEvent.type(within(dlg()).getByLabelText(/Contact email/), "not-an-email");
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record member" }));
    expect(await screen.findByText(/Enter a valid email address/)).toBeTruthy();
    expect(writes).toHaveLength(0);
  });
});

describe("Appointments", () => {
  async function openAppoint() {
    await userEvent.click(await tab("Offices & Appointments"));
    await userEvent.click(await screen.findByRole("button", { name: "Appoint" }));
  }

  it("records an appointment with body, member, office and tenure", async () => {
    world.appointments = [];
    mount(MANAGE);
    await openAppoint();
    await userEvent.selectOptions(within(dlg()).getByLabelText("Governing body"), "3");
    await userEvent.selectOptions(within(dlg()).getByLabelText("Member"), "4");
    await userEvent.type(within(dlg()).getByLabelText("Office or designation"), "Treasurer");
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record appointment" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/appointments", body: { body_id: 3, person_id: 4, designation: "Treasurer", is_authorized_representative: false } });
  });

  it("shows the server's overlap refusal and keeps the form open", async () => {
    world.appointments = [];
    mount(MANAGE);
    await openAppoint();
    await userEvent.selectOptions(within(dlg()).getByLabelText("Governing body"), "3");
    await userEvent.selectOptions(within(dlg()).getByLabelText("Member"), "4");
    await userEvent.type(within(dlg()).getByLabelText("Office or designation"), "Trustee");
    failNext = { status: 409, message: "This member already holds that office in an overlapping period." };
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record appointment" }));
    expect(await screen.findByText(/overlapping period/)).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("rejects an end date before the start without sending", async () => {
    world.appointments = [];
    mount(MANAGE);
    await openAppoint();
    await userEvent.selectOptions(within(dlg()).getByLabelText("Governing body"), "3");
    await userEvent.selectOptions(within(dlg()).getByLabelText("Member"), "4");
    await userEvent.type(within(dlg()).getByLabelText("Office or designation"), "Trustee");
    await userEvent.type(within(dlg()).getByLabelText(/Tenure ends/), "2020-01-01");
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record appointment" }));
    expect(await screen.findByText("The end date cannot be before the start date.")).toBeTruthy();
    expect(writes).toHaveLength(0);
  });

  it("ends a tenure: a reason is needed for resignation, and the record is not deleted", async () => {
    mount(MANAGE);
    await userEvent.click(await tab("Offices & Appointments"));
    await userEvent.click(await screen.findByRole("button", { name: "End tenure" }));
    await userEvent.click(within(dlg()).getByRole("button", { name: "End tenure" }));
    expect(await screen.findByText("Say why the tenure is ending.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await userEvent.type(within(dlg()).getByLabelText("Reason"), "Moved away");
    await userEvent.click(within(dlg()).getByRole("button", { name: "End tenure" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/appointments/6/end", body: { cessation_kind: "RESIGNED", expected_row_version: 1 } });
    expect(screen.queryByRole("button", { name: /delete/i })).toBeNull();
  });

  it("offers Cancel only for a future appointment", async () => {
    world.appointments = [appt({ tenure_state: "FUTURE", effective_from: "2027-06-01" })];
    mount(MANAGE);
    await userEvent.click(await tab("Offices & Appointments"));
    expect(await screen.findByRole("button", { name: "Cancel" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "End tenure" })).toBeNull();
  });

  it("reappoints a past member through a new record and keeps the old one", async () => {
    world.appointments = [appt({ status: "ENDED", tenure_state: "PAST", effective_to: "2026-06-30", cessation_kind: "RESIGNED" })];
    mount(MANAGE);
    await userEvent.click(await tab("Offices & Appointments"));
    await userEvent.click(await screen.findByRole("button", { name: "Reappoint" }));
    expect(within(dlg()).getByText(/earlier record keeps its dates/)).toBeTruthy();
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record reappointment" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ method: "POST", path: "/appointments", body: { body_id: 3, person_id: 4, designation: "Trustee" } });
  });
});

describe("Authorized representatives", () => {
  it("states that a designation grants no access or signing authority", async () => {
    mount(MANAGE);
    await userEvent.click(await tab("Authorized Representatives"));
    expect(await screen.findByText(/creates no sign-in account, role, membership or application permission, and it is not a digital signing authority/)).toBeTruthy();
  });

  it("designates through the appointment model and requires a purpose", async () => {
    world.appointments = [];
    mount(MANAGE);
    await userEvent.click(await tab("Authorized Representatives"));
    await userEvent.click(await screen.findByRole("button", { name: "Designate representative" }));
    await userEvent.selectOptions(within(dlg()).getByLabelText("Governing body"), "3");
    await userEvent.selectOptions(within(dlg()).getByLabelText("Member"), "4");
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record appointment" }));
    expect(await screen.findByText("State what the representative may act for.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await userEvent.type(within(dlg()).getByLabelText("What the representative may act for"), "Bank liaison");
    await userEvent.click(within(dlg()).getByRole("button", { name: "Record appointment" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ is_authorized_representative: true, representation_purpose: "Bank liaison", designation: "Authorized Institutional Representative" });
  });

  it("lists only representatives with their purpose", async () => {
    world.appointments = [appt(), appt({ id: 7, designation: "Liaison", is_authorized_representative: true, representation_purpose: "Bank liaison" })];
    mount(VIEW);
    await userEvent.click(await tab("Authorized Representatives"));
    expect(await screen.findByText("Purpose: Bank liaison")).toBeTruthy();
    expect(screen.queryByText("Trustee")).toBeNull();
    expect(screen.queryByRole("button", { name: "Designate representative" })).toBeNull();
  });
});

describe("History", () => {
  it("asks for the chosen date and offers no edit actions", async () => {
    world.appointments = [appt({ status: "ENDED", tenure_state: "PAST", effective_to: "2026-06-30" })];
    mount(MANAGE);
    await userEvent.click(await tab("Governance History"));
    const date = await screen.findByLabelText("As of");
    fireEvent.change(date, { target: { value: "2026-03-01" } });
    await waitFor(() => expect(reads.some((r) => r.includes("/overview?as_of=2026-03-01"))).toBe(true));
    const panel = screen.getByRole("tabpanel");
    await waitFor(() => expect(within(panel).getAllByText("Asha Synthetic").length).toBeGreaterThan(0));
    expect(within(panel).queryAllByRole("button").filter((b) => /edit|end|cancel|appoint|reappoint|retire/i.test(b.textContent ?? ""))).toHaveLength(0);
  });
});
