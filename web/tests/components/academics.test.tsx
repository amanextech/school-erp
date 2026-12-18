import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AcademicSetup } from "@/components/academics/academic-setup";
import { yearEffect } from "@/components/academics/common";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { AcademicYear } from "@/lib/api/academics";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const year = (over: Partial<AcademicYear> = {}): AcademicYear => ({
  id: 4, year_code: "2026-27", name: "Year 2026-27", starts_on: "2026-04-01", ends_on: "2027-03-31", status: "DRAFT",
  academic_config_id: null, effective_timezone: "Asia/Kolkata", activated_at: null, row_version: 2, ...over,
});

let years: AcademicYear[];
let entries: Record<string, unknown>[];
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
let failNext: { status: number; code: string; message: string } | null = null;

const board = {
  id: 1, board_code: "CBSE", name: "Central Board of Secondary Education", short_name: "CBSE", description: null, is_system: true, status: "ACTIVE",
  templates: [{ id: 3, board_id: 1, template_code: "CBSE_STD", name: "CBSE starter", description: null, status: "ACTIVE", latest_version_id: 7, latest_version_number: 1, latest_version_label: "v1" }],
};
const config = {
  id: 9, config_code: "STD", name: "Standard", version_number: 1, source_board_id: 1, source_template_version_id: null,
  status: "DRAFT", effective_from: "2026-04-01", effective_to: null, row_version: 1,
};

function stubApi() {
  writes.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = url.replace(/^.*\/api\/v1/, "").split("?")[0];
    const reply = (status: number, b: unknown) => new Response(JSON.stringify(b), { status });
    const page = (items: unknown[]) => reply(200, { items, total: items.length, limit: 20, offset: 0 });
    if (path === "/auth/csrf") return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    const route = path.replace(/^\/organizations\/\d+\/schools\/\d+/, "");
    if (method !== "GET") {
      const body = JSON.parse(String(init.body));
      writes.push({ method, path: route, body });
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: f.code, message: f.message, details: null });
      }
      return reply(200, { ...config, ...year(), title: body.title, name: body.name ?? "Year 2026-27" });
    }
    if (route === "/academic-boards") return reply(200, { items: [board] });
    if (route === "/academic-configs") return page([config]);
    if (route.startsWith("/academic-templates/")) return reply(200, { items: [{ id: 7, version_number: 1, version_label: "v1", status: "ACTIVE", disclaimer: "Starter only, not certified.", structure_json: { classes: [{ name: "Class 1" }] } }] });
    if (route === "/academic-years") return page(years);
    if (route.endsWith("/terms")) return reply(200, { items: [] });
    if (route.endsWith("/calendar-entries")) return reply(200, { items: entries });
    const one = /^\/academic-years\/(\d+)$/.exec(route);
    if (one) return reply(200, years.find((y) => y.id === Number(one[1])));
    return reply(404, { code: "NOT_FOUND", message: "no" });
  });
}

function show(permissions: string[] = ["academic.view", "academic.manage", "academic_calendar.manage"]) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = [];
  me.memberships[0].school_permissions = { "17": permissions };
  const trust = data.organizations[0] as Organization;
  render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust, reload: async () => {} }}>
        <AcademicSetup schoolId={17} />
      </TrustProvider>
    </SessionContext.Provider>,
  );
  return trust.id;
}

const tab = (name: string) => userEvent.click(screen.getByRole("tab", { name }));
const dialog = () => within(screen.getByRole("dialog"));

beforeEach(() => {
  years = [year()];
  entries = [];
  failNext = null;
  stubApi();
});
afterEach(() => vi.unstubAllGlobals());

describe("Academic year effect (IST)", () => {
  const active = year({ status: "ACTIVE", activated_at: "2026-03-01T00:00:00Z" });
  it("never presents a draft or abandoned calendar as effective", () => {
    expect(yearEffect(year()).label).toBe("Not in effect");
    expect(yearEffect(year({ status: "ARCHIVED" })).label).toBe("Never took effect");
    expect(yearEffect(year({ status: "CLOSED", activated_at: "2026-03-01T00:00:00Z" })).label).toBe("Historical");
  });
  it("decides upcoming, current and past on the Indian date", () => {
    // 31 March 2026, 20:00 UTC is already 1 April in India.
    expect(yearEffect(active, new Date("2026-03-31T20:00:00Z")).label).toBe("Current");
    expect(yearEffect(active, new Date("2026-03-31T17:00:00Z")).label).toBe("Upcoming");
    expect(yearEffect(active, new Date("2027-04-01T06:00:00Z")).label).toBe("Past end date");
  });
});

describe("Academic boards and templates (SCH-010)", () => {
  it("lists boards, states they are not affiliation, and selects one for a new configuration", async () => {
    show();
    expect(await screen.findByText("Central Board of Secondary Education")).toBeTruthy();
    expect(screen.getByText(/not a record of affiliation or recognition/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Select CBSE for a new configuration" }));
    await userEvent.type(dialog().getByLabelText("Configuration code"), "MAIN");
    await userEvent.type(dialog().getByLabelText("Configuration name"), "Main setup");
    await userEvent.click(dialog().getByRole("button", { name: "Create draft configuration" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/academic-configs", body: { config_code: "MAIN", source_board_id: 1, source_config_id: null, effective_to: null } });
  });

  it("shows a product template read-only, creates from it, and links to Trust templates", async () => {
    const org = show();
    await tab("Academic templates");
    await userEvent.click(await screen.findByRole("button", { name: "View CBSE starter" }));
    expect(await screen.findByText("Starter only, not certified.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Edit|Delete|Retire/ })).toBeNull();
    expect(screen.getByRole("link", { name: "Open Trust templates" }).getAttribute("href")).toBe(`/trusts/${org}/schools/17/trust-templates`);

    failNext = { status: 409, code: "CONFLICT", message: "An active academic configuration with overlapping effective dates already exists." };
    await userEvent.click(screen.getByRole("button", { name: "Use CBSE starter" }));
    await userEvent.type(dialog().getByLabelText("Configuration code"), "STD");
    await userEvent.type(dialog().getByLabelText("Configuration name"), "Standard");
    await userEvent.click(dialog().getByRole("button", { name: "Create from template" }));
    expect(await screen.findByText(/overlapping effective dates/)).toBeTruthy();
    expect(writes[0]).toMatchObject({ path: "/academic-configs/from-template", body: { template_version_id: 7, activate: false } });
  });
});

describe("Academic years and calendars (SCH-011)", () => {
  it("creates a draft year and refuses an inverted range before sending", async () => {
    show();
    await tab("Academic years");
    await userEvent.click(await screen.findByRole("button", { name: "Add academic year" }));
    await userEvent.type(dialog().getByLabelText("Year code"), "2027-28");
    await userEvent.type(dialog().getByLabelText("Name"), "Year 2027-28");
    await userEvent.type(dialog().getByLabelText("First day"), "2027-04-01");
    await userEvent.type(dialog().getByLabelText("Last day"), "2027-03-01");
    await userEvent.click(dialog().getByRole("button", { name: "Create draft year" }));
    expect(dialog().getByText("The last day cannot be before the first day.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await userEvent.clear(dialog().getByLabelText("Last day"));
    await userEvent.type(dialog().getByLabelText("Last day"), "2028-03-31");
    await userEvent.click(dialog().getByRole("button", { name: "Create draft year" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ year_code: "2027-28", ends_on: "2028-03-31", academic_config_id: null });
  });

  it("sends only changed fields, shows the server's refusal, and confirms a lifecycle action", async () => {
    show();
    await tab("Academic years");
    await userEvent.click(await screen.findByRole("button", { name: "Edit Year 2026-27" }));
    await userEvent.clear(dialog().getByLabelText("Name"));
    await userEvent.type(dialog().getByLabelText("Name"), "Renamed");
    failNext = { status: 409, code: "CONFLICT", message: "Existing terms fall outside the updated academic year dates." };
    await userEvent.click(dialog().getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/Existing terms fall outside/)).toBeTruthy();
    expect(writes[0]).toMatchObject({ method: "PATCH", body: { expected_row_version: 2, name: "Renamed" } });
    expect(Object.keys(writes[0].body)).toHaveLength(2);
    await userEvent.click(dialog().getByRole("button", { name: "Cancel" }));

    await userEvent.click(screen.getByRole("button", { name: "Activate Year 2026-27" }));
    await userEvent.click(dialog().getByRole("button", { name: "Activate year" }));
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1]).toMatchObject({ path: "/academic-years/4/lifecycle", body: { action: "ACTIVATE", expected_row_version: 2 } });
  });

  it("keeps closed years and their calendars read-only", async () => {
    years = [year({ status: "CLOSED", activated_at: "2026-03-01T00:00:00Z" })];
    entries = [{ id: 1, academic_term_id: null, title: "Diwali", entry_type: "HOLIDAY", starts_on: "2026-11-08", ends_on: "2026-11-10", description: null, is_working_day: false, status: "ACTIVE", row_version: 1 }];
    show();
    await tab("Academic years");
    await screen.findByRole("button", { name: "Archive Year 2026-27" });
    expect(screen.queryByRole("button", { name: /^(Edit|Activate|Close) / })).toBeNull();
    await tab("Academic calendars");
    expect(await screen.findByText("Diwali")).toBeTruthy();
    expect(screen.getByText("Historical")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Add term|Add calendar entry|Edit|Cancel entry/ })).toBeNull();
  });

  it("warns that a draft calendar is not in effect and records an entry and its cancellation", async () => {
    entries = [{ id: 6, academic_term_id: null, title: "Founders day", entry_type: "ACADEMIC_EVENT", starts_on: "2026-07-01", ends_on: "2026-07-01", description: null, is_working_day: null, status: "ACTIVE", row_version: 3 }];
    show();
    await tab("Academic calendars");
    expect(await screen.findByText("Not in effect")).toBeTruthy();
    await userEvent.click(await screen.findByRole("button", { name: "Add calendar entry" }));
    await userEvent.type(dialog().getByLabelText("Title"), "Independence Day");
    await userEvent.type(dialog().getByLabelText("First day"), "2026-08-15");
    await userEvent.click(dialog().getByRole("button", { name: "Save entry" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ entry_type: "HOLIDAY", starts_on: "2026-08-15", ends_on: "2026-08-15", is_working_day: null });

    await userEvent.click(await screen.findByRole("button", { name: "Cancel entry Founders day" }));
    await userEvent.click(dialog().getByRole("button", { name: "Cancel this entry" }));
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1]).toMatchObject({ method: "PATCH", path: "/academic-years/4/calendar-entries/6", body: { status: "CANCELLED", expected_row_version: 3 } });
  });

  it("offers no changes to a viewer", async () => {
    show(["academic.view"]);
    expect(await screen.findByText("Central Board of Secondary Education")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Select |Activate / })).toBeNull();
    await tab("Academic years");
    await screen.findByText("Year 2026-27");
    expect(screen.queryByRole("button", { name: /Add academic year|^Edit |^Activate |^Archive / })).toBeNull();
    await tab("Academic calendars");
    await screen.findByText("Not in effect");
    expect(screen.queryByRole("button", { name: /Add / })).toBeNull();
  });
});
