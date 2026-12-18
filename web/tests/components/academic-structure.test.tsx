import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AcademicSetup } from "@/components/academics/academic-setup";
import { configTiming } from "@/components/academics/structure";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { AcademicConfig } from "@/lib/api/academics";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const config = (over: Partial<AcademicConfig> = {}): AcademicConfig => ({
  id: 9, config_code: "STD", name: "Standard", version_number: 1, source_board_id: null, source_template_version_id: 7,
  status: "DRAFT", effective_from: "2026-04-01", effective_to: null, is_locked_for_history: false, row_version: 3, ...over,
});

const unit = { display_order: 1, status: "ACTIVE", row_version: 2 };
const dates = { effective_from: null, effective_to: null };
const structure = () => ({
  levels: [{ ...unit, ...dates, id: 1, level_code: "SEC", name: "Secondary", parent_level_id: null }],
  streams: [{ ...unit, id: 2, stream_code: "SCI", name: "Science stream", department_id: 5, department_name_snapshot: "Sciences" }],
  classes: [{ ...unit, ...dates, id: 3, class_code: "C11", name: "Class 11", level_id: 1, department_id: 5, department_name_snapshot: "Sciences", allows_streams: true }],
  sections: [{ ...unit, ...dates, id: 4, section_code: "A", name: "Section A", class_id: 3, stream_id: 2, capacity: 40 }],
});

let current: AcademicConfig;
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
const reads: string[] = [];
let failNext: { status: number; code: string; message: string } | null = null;

function stubApi() {
  writes.length = 0;
  reads.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const path = full.split("?")[0];
    const reply = (status: number, b: unknown) => new Response(JSON.stringify(b), { status });
    if (path === "/auth/csrf") return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    const route = full.replace(/^\/organizations\/\d+\/schools\/\d+/, "");
    const bare = route.split("?")[0];
    if (method !== "GET") {
      writes.push({ method, path: bare, body: JSON.parse(String(init.body)) });
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: f.code, message: f.message, details: null });
      }
      return reply(200, { ...current, id: bare === "/academic-configs" ? 10 : 9, name: JSON.parse(String(init.body)).name ?? "Saved" });
    }
    reads.push(route);
    if (bare === "/academic-boards") return reply(200, { items: [] });
    if (bare === "/academic-configs") return reply(200, { items: [current], total: 1, limit: 20, offset: 0 });
    if (/^\/academic-configs\/\d+$/.test(bare)) return reply(200, { config: current, ...structure() });
    if (bare === "/academic-departments") return reply(200, { items: [{ ...unit, id: 5, department_code: "SCN", name: "Science and Technology", description: null }] });
    return reply(404, { code: "NOT_FOUND", message: "no" });
  });
}

function show(permissions: string[] = ["academic.view", "academic.manage"]) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = [];
  me.memberships[0].school_permissions = { "17": permissions };
  render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust: data.organizations[0] as Organization, reload: async () => {} }}>
        <AcademicSetup schoolId={17} />
      </TrustProvider>
    </SessionContext.Provider>,
  );
}

const click = (name: string | RegExp, role: "button" | "tab" = "button") => userEvent.click(screen.getByRole(role, { name }));
const dialog = () => within(screen.getByRole("dialog"));
const open = async () => {
  await click("Configurations", "tab");
  await userEvent.click(await screen.findByRole("button", { name: "Open Standard version 1" }));
  await screen.findByRole("heading", { name: /Standard · version 1/ });
};

beforeEach(() => {
  current = config();
  failNext = null;
  stubApi();
});
afterEach(() => vi.unstubAllGlobals());

describe("Academic structure (SCH-012)", () => {
  it("shows the hierarchy from one detail call, with the department name recorded on the unit", async () => {
    show();
    await open();
    expect(screen.getByText("Secondary")).toBeTruthy();
    expect(screen.getByText("Section A (Science stream)", { exact: false })).toBeTruthy();
    // Editable configuration: the recorded name is shown and the later rename only noted.
    expect(await screen.findByText(/Sciences \(now Science and Technology\)/)).toBeTruthy();
    expect(reads.filter((r) => /\/(levels|classes|sections|streams)/.test(r))).toEqual([]);
  });

  it("creates a section under its class and shows the server's refusal", async () => {
    show();
    await open();
    await click("Sections", "tab");
    await click("Add section");
    const d = dialog();
    await userEvent.selectOptions(d.getByLabelText("Class"), "3");
    await userEvent.type(d.getByLabelText("Code"), "A");
    await userEvent.type(d.getByLabelText("Name"), "Again");
    failNext = { status: 409, code: "CONFLICT", message: "section_code already exists in this class." };
    await userEvent.click(d.getByRole("button", { name: "Add section" }));
    expect((await d.findByRole("alert")).textContent).toContain("section_code already exists");
    expect(writes.at(-1)).toMatchObject({
      method: "POST", path: "/academic-configs/9/sections",
      body: { class_id: 3, section_code: "A", name: "Again", stream_id: null, capacity: null, display_order: 1, effective_from: null, effective_to: null },
    });
  });

  it("amends only what changed, and can clear a relationship", async () => {
    show();
    await open();
    await click("Classes", "tab");
    await click("Edit class Class 11");
    expect(dialog().queryByLabelText("Code")).toBeNull();
    await userEvent.selectOptions(dialog().getByLabelText(/^Level/), "");
    await userEvent.click(dialog().getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ method: "PATCH", path: "/academic-configs/9/classes/3" });
    expect(writes[0].body).toEqual({ expected_row_version: 2, level_id: null });
  });

  it("deactivates only after confirmation", async () => {
    show();
    await open();
    await click("Streams", "tab");
    await click("Deactivate stream Science stream");
    expect(writes).toHaveLength(0);
    await userEvent.click(dialog().getByRole("button", { name: "Deactivate stream" }));
    await waitFor(() => expect(writes[0]?.body).toEqual({ expected_row_version: 2, status: "INACTIVE" }));
  });
});

describe("Departments (SCH-017)", () => {
  it("creates and deactivates School departments", async () => {
    show();
    await click("Departments", "tab");
    await userEvent.click(await screen.findByRole("button", { name: "Add department" }));
    await userEvent.type(dialog().getByLabelText("Department code"), "LAN");
    await userEvent.type(dialog().getByLabelText("Department name"), "Languages");
    await userEvent.click(dialog().getByRole("button", { name: "Add department" }));
    await waitFor(() => expect(writes[0]).toMatchObject({ path: "/academic-departments", body: { department_code: "LAN", name: "Languages", description: null, display_order: 1 } }));
    await userEvent.click(await screen.findByRole("button", { name: "Deactivate Science and Technology" }));
    await userEvent.click(dialog().getByRole("button", { name: "Deactivate department" }));
    await waitFor(() => expect(writes[1]).toMatchObject({ path: "/academic-departments/5", body: { status: "INACTIVE" } }));
  });
});

describe("Configuration history (SCH-018)", () => {
  it("keeps a configuration in use read-only and offers a new version instead", async () => {
    current = config({ status: "ACTIVE", is_locked_for_history: true });
    show();
    await open();
    expect(screen.getByText(/kept as history/)).toBeTruthy();
    // History shows the recorded name only.
    expect(screen.queryByText(/now Science and Technology/)).toBeNull();
    await click("Classes", "tab");
    expect(screen.queryByRole("button", { name: /Add class|Edit class/ })).toBeNull();

    await click("Edit details");
    expect(dialog().queryByLabelText(/Effective from/)).toBeNull();
    await userEvent.click(dialog().getByRole("button", { name: "Cancel" }));

    await click("Create new version");
    await userEvent.click(dialog().getByRole("button", { name: "Create new version" }));
    await waitFor(() => expect(writes[0]).toMatchObject({ method: "POST", path: "/academic-configs", body: { config_code: "STD", source_config_id: 9 } }));
  });

  it("offers no change at all on an archived configuration except a new version", async () => {
    current = config({ status: "ARCHIVED", is_locked_for_history: true });
    show();
    await open();
    expect(screen.queryByRole("button", { name: /Edit details|Archive|Activate/ })).toBeNull();
  });

  it("views the structure as of a date without offering changes", async () => {
    show();
    await open();
    await userEvent.type(screen.getByLabelText(/View the structure as of/), "2026-05-01");
    await click("Show that date");
    await screen.findByText(/Showing the structure as of/);
    expect(reads).toContain("/academic-configs/9?as_of=2026-05-01");
    expect(screen.queryByRole("button", { name: /Edit details|Archive|Activate|Create new version/ })).toBeNull();
  });

  it("confirms before archiving and explains the effect", async () => {
    current = config({ status: "ACTIVE" });
    show();
    await open();
    await click("Archive");
    expect(dialog().getByText(/active academic year\s+that uses it prevents this/)).toBeTruthy();
    failNext = { status: 409, code: "CONFLICT", message: "Cannot archive an academic configuration used by an active academic year." };
    await userEvent.click(dialog().getByRole("button", { name: "Archive configuration" }));
    expect((await dialog().findByRole("alert")).textContent).toContain("used by an active academic year");
    // The record is refreshed behind the dialog; the reason must still be there afterwards.
    await waitFor(() => expect(reads.filter((r) => r === "/academic-configs/9").length).toBeGreaterThan(1));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(dialog().getByRole("alert")).toBeTruthy();
    expect(writes[0]).toMatchObject({ path: "/academic-configs/9/archive", body: { expected_row_version: 3 } });
  });

  it("is read-only without the management permission", async () => {
    show(["academic.view"]);
    await open();
    await click("Levels", "tab");
    expect(screen.queryByRole("button", { name: /Add level|Edit|Archive|Create new version/ })).toBeNull();
  });

  it("places today against the configuration's dates in IST", () => {
    const active = config({ status: "ACTIVE", effective_from: "2026-04-01", effective_to: "2027-04-01" });
    expect(configTiming(active, new Date("2026-03-31T18:29:00Z")).label).toBe("Starts later");
    expect(configTiming(active, new Date("2026-03-31T18:31:00Z")).label).toBe("In its effective period");
    expect(configTiming(active, new Date("2027-03-31T18:31:00Z")).label).toBe("Period ended");
  });
});
