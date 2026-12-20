import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Schools } from "@/components/trusts/schools";
import { TrustProfile } from "@/components/trusts/profile";
import { SchoolProfile } from "@/components/trusts/school-profile";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization, School } from "@/lib/api/organizations";
import { INSTITUTION_TIME_ZONE, formatDateTime, todayAtInstitution } from "@/lib/format";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => ({
  ...(await import("../support/navigation")).nextNavigationMock,
  useParams: () => ({ schoolId: "5" }),
}));

const school = (over: Partial<School> = {}): School => ({
  id: 5, organization_id: 9001, school_code: "A1", legal_name: "Alpha Legal", display_name: "Alpha School",
  timezone: null, effective_timezone: "Asia/Kolkata", timezone_inherited: true,
  contact_email: null, contact_phone: null, contact_address: null, status: "ACTIVE",
  created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", row_version: 3, ...over,
});

let current: School;
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
let failNext: { status: number; message: string } | null = null;

function stubApi() {
  writes.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const [path] = full.split("?");
    const reply = (status: number, b: unknown) => new Response(JSON.stringify(b), { status });
    if (path === "/auth/csrf") return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    if (path === "/workspaces") return reply(200, { workspaces: [], recommended_entry: "EMPTY" });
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
      if (route === "/schools") return reply(201, school({ id: 8, display_name: String(body.display_name), school_code: String(body.school_code) }));
      current = school({ status: body.target_status as School["status"], row_version: current.row_version + 1 });
      return reply(200, current);
    }
    if (route === "/schools") return reply(200, { items: [current], total: 1, limit: 25, offset: 0 });
    if (route === "/schools/5") return reply(200, current);
    if (route === "/schools/5/working-day-resolution") {
      return reply(200, { target_date: "2026-12-20", timezone: "Asia/Kolkata", is_working_day: false, resolution_source: "WORKING_PATTERN", from_historical_record: false, operating_windows: [] });
    }
    return reply(404, { code: "NOT_FOUND", message: "no route", details: null });
  });
}

function mount(ui: React.ReactElement, tenant: string[], schoolPerms: string[] = []) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = tenant;
  me.memberships[0].school_permissions = schoolPerms.length ? { "5": schoolPerms } : {};
  render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust: data.organizations[0] as Organization, reload: async () => {} }}>{ui}</TrustProvider>
    </SessionContext.Provider>,
  );
}

beforeEach(() => {
  failNext = null;
  current = school();
  stubApi();
});
afterEach(() => vi.unstubAllGlobals());

describe("Indian Standard Time helpers", () => {
  it("uses the Asia/Kolkata calendar day, not the UTC day", () => {
    expect(INSTITUTION_TIME_ZONE).toBe("Asia/Kolkata");
    // 20:00 UTC on 17 Dec is already 01:30 on 18 Dec in India.
    expect(todayAtInstitution(new Date("2026-12-17T20:00:00Z"))).toBe("2026-12-18");
    expect(todayAtInstitution(new Date("2026-12-17T10:00:00Z"))).toBe("2026-12-17");
    // A record older than the policy keeps its own zone for its business date.
    expect(todayAtInstitution(new Date("2026-12-17T20:00:00Z"), "Europe/London")).toBe("2026-12-17");
    expect(formatDateTime("2026-12-17T20:00:00Z")).toMatch(/18 Dec 2026.*1:30/i);
  });
});

describe("School registration (SCH-002)", () => {
  it("offers no time zone choice and sends only the fields the API accepts", async () => {
    mount(<Schools />, ["school.view", "school.manage"]);
    await userEvent.click(await screen.findByRole("button", { name: "Add a school" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).queryByLabelText(/time zone/i)).toBeNull();
    expect(within(dialog).queryByRole("combobox")).toBeNull();
    expect(within(dialog).getByText(/Indian Standard Time \(IST\)/)).toBeTruthy();
    await userEvent.click(within(dialog).getByRole("button", { name: "Add school" }));
    expect(await within(dialog).findByText("Enter a school code.")).toBeTruthy();
    await userEvent.type(within(dialog).getByLabelText("School code"), "N1");
    await userEvent.type(within(dialog).getByLabelText("Legal name"), "New Legal");
    await userEvent.type(within(dialog).getByLabelText("Display name"), "New School");
    await userEvent.dblClick(within(dialog).getByRole("button", { name: "Add school" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(Object.keys(writes[0].body).sort()).toEqual(["display_name", "legal_name", "school_code"]);
    expect(await screen.findByRole("link", { name: "Open its profile" })).toBeTruthy();
  });

  it("shows the server's duplicate refusal", async () => {
    failNext = { status: 409, message: "A school with this code already exists." };
    mount(<Schools />, ["school.view", "school.manage"]);
    await userEvent.click(await screen.findByRole("button", { name: "Add a school" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("School code"), "A1");
    await userEvent.type(within(dialog).getByLabelText("Legal name"), "x");
    await userEvent.type(within(dialog).getByLabelText("Display name"), "x");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add school" }));
    expect(await within(dialog).findByText(/already exists/)).toBeTruthy();
  });
});

describe("School Profile navigation into Student Management", () => {
  it("links to the School's students for someone who can view students", async () => {
    mount(<SchoolProfile schoolId={5} />, ["school.view", "student.view"]);
    const link = await screen.findByRole("link", { name: "Open Student Management" });
    expect(link.getAttribute("href")).toMatch(/\/schools\/5\/students$/);
  });

  it("offers no Students link without the student view permission", async () => {
    mount(<SchoolProfile schoolId={5} />, ["school.view"]);
    await screen.findByText(/School profile under/);
    expect(screen.queryByRole("link", { name: "Open Student Management" })).toBeNull();
  });
});

describe("School lifecycle (SCH-004)", () => {
  it("deactivates with a reason and the record version, once", async () => {
    mount(<SchoolProfile schoolId={5} />, ["school.view", "school.administer"]);
    await userEvent.click(await screen.findByRole("button", { name: "Deactivate school" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Deactivate school" }));
    expect(await within(dialog).findByText(/Enter the reason/)).toBeTruthy();
    expect(writes).toHaveLength(0);
    await userEvent.type(within(dialog).getByLabelText("Reason"), "Closed for renovation");
    await userEvent.dblClick(within(dialog).getByRole("button", { name: "Deactivate school" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ method: "POST", path: "/schools/5/lifecycle", body: { target_status: "INACTIVE", reason: "Closed for renovation", expected_row_version: 3 } });
    expect(await screen.findByText("School deactivated.")).toBeTruthy();
    expect(await screen.findByRole("button", { name: "Reactivate school" })).toBeTruthy();
  });

  it("reactivates an inactive school", async () => {
    current = school({ status: "INACTIVE" });
    mount(<SchoolProfile schoolId={5} />, ["school.view", "school.administer"]);
    await userEvent.click(await screen.findByRole("button", { name: "Reactivate school" }));
    await userEvent.type(within(screen.getByRole("dialog")).getByLabelText("Reason"), "Reopened");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Reactivate school" }));
    await waitFor(() => expect(writes[0].body.target_status).toBe("ACTIVE"));
    expect(await screen.findByText("School reactivated.")).toBeTruthy();
  });

  it("presents the server's refusal and offers no control without authority", async () => {
    failNext = { status: 409, message: "School is already INACTIVE." };
    mount(<SchoolProfile schoolId={5} />, ["school.view", "school.administer"]);
    await userEvent.click(await screen.findByRole("button", { name: "Deactivate school" }));
    await userEvent.type(within(screen.getByRole("dialog")).getByLabelText("Reason"), "x");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Deactivate school" }));
    expect(await within(screen.getByRole("dialog")).findByText(/already INACTIVE/)).toBeTruthy();
  });

  it("offers a School-scoped Principal the status but no lifecycle control (DEC-SCH-001)", async () => {
    mount(<SchoolProfile schoolId={5} />, [], ["school.view", "school.manage", "school.administer"]);
    await screen.findByRole("heading", { name: "Alpha School" });
    expect(screen.getByText("Active")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Edit profile" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Deactivate school|Reactivate school/ })).toBeNull();
  });

  it("offers no register lifecycle action for School-scoped authority", async () => {
    mount(<Schools />, ["school.view"], ["school.administer"]);
    await screen.findByRole("link", { name: "Open profile of Alpha School" });
    expect(screen.queryByRole("button", { name: /Deactivate|Reactivate/ })).toBeNull();
  });

  it("hides lifecycle actions from users without school administration", async () => {
    mount(<SchoolProfile schoolId={5} />, ["school.view"]);
    await screen.findByRole("heading", { name: "Alpha School" });
    expect(screen.queryByRole("button", { name: /Deactivate school|Reactivate school/ })).toBeNull();
  });

  it("lists the register with a status and a lifecycle action per school", async () => {
    mount(<Schools />, ["school.view", "school.administer"]);
    expect(await screen.findByRole("button", { name: "Deactivate Alpha School" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open profile of Alpha School" })).toBeTruthy();
  });
});

describe("Time zone display and working day (SCH-019)", () => {
  it("shows IST for an Asia/Kolkata School and never relabels another zone", async () => {
    mount(<SchoolProfile schoolId={5} />, ["school.view"]);
    expect(await screen.findByText("Indian Standard Time (IST)")).toBeTruthy();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("shows a non-IST effective zone exactly as the server reports it", async () => {
    current = school({ effective_timezone: "Europe/London" });
    mount(<SchoolProfile schoolId={5} />, ["school.view"]);
    expect(await screen.findByText("Europe/London")).toBeTruthy();
    expect(screen.queryByText("Indian Standard Time (IST)")).toBeNull();
  });

  it("asks the server for the working-day answer", async () => {
    mount(<SchoolProfile schoolId={5} />, ["school.view", "academic.view"]);
    await userEvent.click(await screen.findByRole("button", { name: "Check working day" }));
    expect(await screen.findByText(/not a working day in Indian Standard Time/)).toBeTruthy();
  });

  it("omits the working-day check without calendar access", async () => {
    mount(<SchoolProfile schoolId={5} />, ["school.view"]);
    await screen.findByRole("heading", { name: "Alpha School" });
    expect(screen.queryByRole("button", { name: "Check working day" })).toBeNull();
  });
});

describe("Trust time zone (DEC-IST-001)", () => {
  function mountTrust(timezone: string) {
    const data = createData();
    const me = meFor(data);
    me.memberships[0].tenant_permissions = ["organization.view", "organization.manage"];
    render(
      <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
        <TrustProvider value={{ trust: { ...(data.organizations[0] as Organization), timezone }, reload: async () => {} }}><TrustProfile /></TrustProvider>
      </SessionContext.Provider>,
    );
  }

  it("offers no time zone control for an IST Trust", async () => {
    mountTrust("Asia/Kolkata");
    await userEvent.click(await screen.findByRole("button", { name: "Edit details" }));
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByLabelText(/^time zone/i)).toBeNull();
  });

  it("offers only the correction to IST for an older non-IST Trust", async () => {
    mountTrust("Europe/London");
    await userEvent.click(await screen.findByRole("button", { name: "Edit details" }));
    expect(screen.queryByRole("combobox")).toBeNull();
    await userEvent.click(screen.getByRole("checkbox", { name: /Change to Indian Standard Time/ }));
    await userEvent.click(screen.getByRole("button", { name: /Save/ }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body.timezone).toBe("Asia/Kolkata");
    expect(Object.keys(writes[0].body).sort()).toEqual(["expected_row_version", "timezone"]);
  });
});
