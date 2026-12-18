import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AcademicSetup } from "@/components/academics/academic-setup";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { ProgressionRule } from "@/lib/api/academics";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const config = {
  id: 9, config_code: "STD", name: "Standard", version_number: 1, source_board_id: null, source_template_version_id: null,
  status: "ACTIVE", effective_from: "2026-04-01", effective_to: null, is_locked_for_history: false, row_version: 3,
};
const unit = { display_order: 1, status: "ACTIVE", row_version: 1, effective_from: null, effective_to: null };
const classes = [
  { ...unit, id: 3, class_code: "C11", name: "Class 11", level_id: null, department_id: null, department_name_snapshot: null, allows_streams: true },
  { ...unit, id: 4, class_code: "C12", name: "Class 12", level_id: null, department_id: null, department_name_snapshot: null, allows_streams: true },
  { ...unit, id: 5, class_code: "C10", name: "Class 10", level_id: null, department_id: null, department_name_snapshot: null, allows_streams: false },
];
const streams = [{ id: 6, stream_code: "SCI", name: "Science", department_id: null, department_name_snapshot: null, status: "ACTIVE", row_version: 1, display_order: 1 }];

const rule = (over: Partial<ProgressionRule> = {}): ProgressionRule => ({
  id: 7, config_id: 9, rule_name: "Up to 12", source_class_id: 3, source_stream_id: null, outcome_type: "PROMOTE", target_class_id: 4,
  target_stream_id: null, is_default: true, requires_approval: false, criteria_json: null, effective_from: "2020-04-01", effective_to: null,
  status: "ACTIVE", row_version: 2, ...over,
});

let rules: ProgressionRule[];
const writes: { path: string; body: Record<string, unknown> }[] = [];
const reads: string[] = [];
let failNext: { status: number; code: string; message: string } | null = null;

function stubApi() {
  writes.length = 0;
  reads.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const reply = (status: number, b: unknown) => new Response(JSON.stringify(b), { status });
    if (full.startsWith("/auth/csrf")) return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (full.startsWith("/auth/session")) return reply(200, { id: 1 });
    const route = full.replace(/^\/organizations\/\d+\/schools\/\d+/, "");
    const bare = route.split("?")[0];
    if (method !== "GET") {
      writes.push({ path: bare, body: JSON.parse(String(init.body)) });
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: f.code, message: f.message, details: null });
      }
      return reply(200, rule({ rule_name: "Saved", status: "DRAFT" }));
    }
    reads.push(route);
    if (bare === "/academic-boards") return reply(200, { items: [] });
    if (bare === "/academic-configs") return reply(200, { items: [config], total: 1, limit: 100, offset: 0 });
    if (bare === "/academic-configs/9") return reply(200, { config, levels: [], streams, classes, sections: [] });
    if (bare === "/academic-progression-rules") return reply(200, { items: rules });
    if (bare === "/academic-progression-rules/preview") return reply(200, { default_rule: rules[0], available_pathways: rules });
    return reply(404, { code: "NOT_FOUND", message: "no" });
  });
}

async function show(permissions: string[] = ["academic.view", "academic_progression.manage"]) {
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
  await userEvent.click(screen.getByRole("tab", { name: "Progression rules" }));
  await screen.findByRole("heading", { name: "Progression rules" });
}

const dialog = () => within(screen.getByRole("dialog"));
const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  rules = [];
  failNext = null;
  stubApi();
});
afterEach(() => vi.unstubAllGlobals());

describe("Class progression rules (SCH-013)", () => {
  it("shows an empty register and creates a rule from class names", async () => {
    await show();
    expect(await screen.findByText("No progression rules")).toBeTruthy();
    await press("Add progression rule");
    await userEvent.type(dialog().getByLabelText("Rule name"), "Up");
    await userEvent.selectOptions(dialog().getByLabelText("From class"), "3");
    // A class is never offered as its own promotion.
    expect(within(dialog().getByLabelText("To class")).queryByRole("option", { name: "Class 11" })).toBeNull();
    await userEvent.selectOptions(dialog().getByLabelText("To class"), "4");
    await userEvent.click(dialog().getByRole("button", { name: "Create draft rule" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ config_id: 9, source_class_id: 3, target_class_id: 4, outcome_type: "PROMOTE", is_default: true, source_stream_id: null, effective_to: null });
    expect(writes[0].body).not.toHaveProperty("criteria_json");
  });

  it("asks for no destination when graduating and keeps the class when retaining", async () => {
    await show();
    await press("Add progression rule");
    await userEvent.type(dialog().getByLabelText("Rule name"), "Done");
    await userEvent.selectOptions(dialog().getByLabelText("From class"), "4");
    await userEvent.selectOptions(dialog().getByLabelText("Outcome"), "GRADUATE");
    expect(dialog().queryByLabelText("To class")).toBeNull();
    await userEvent.click(dialog().getByRole("button", { name: "Create draft rule" }));
    await waitFor(() => expect(writes[0]?.body).toMatchObject({ outcome_type: "GRADUATE", target_class_id: null }));

    await press("Add progression rule");
    await userEvent.type(dialog().getByLabelText("Rule name"), "Again");
    await userEvent.selectOptions(dialog().getByLabelText("From class"), "3");
    await userEvent.selectOptions(dialog().getByLabelText("Outcome"), "RETAIN");
    await userEvent.click(dialog().getByRole("button", { name: "Create draft rule" }));
    await waitFor(() => expect(writes[1]?.body).toMatchObject({ outcome_type: "RETAIN", source_class_id: 3, target_class_id: 3 }));
  });

  it("offers a stream only for a class that allows streams, and clears it when the class changes", async () => {
    await show();
    await press("Add progression rule");
    await userEvent.type(dialog().getByLabelText("Rule name"), "Science");
    await userEvent.selectOptions(dialog().getByLabelText("From class"), "5");
    expect(dialog().queryByLabelText(/From stream/)).toBeNull();
    await userEvent.selectOptions(dialog().getByLabelText("From class"), "3");
    await userEvent.selectOptions(dialog().getByLabelText(/From stream/), "6");
    await userEvent.selectOptions(dialog().getByLabelText("From class"), "5");
    await userEvent.selectOptions(dialog().getByLabelText("To class"), "4");
    await userEvent.selectOptions(dialog().getByLabelText(/To stream/), "6");
    failNext = { status: 409, code: "CONFLICT", message: "An identical progression rule already exists for an overlapping period." };
    await userEvent.click(dialog().getByRole("button", { name: "Create draft rule" }));
    expect((await dialog().findByRole("alert")).textContent).toContain("identical progression rule");
    expect(writes[0].body).toMatchObject({ source_class_id: 5, source_stream_id: null, target_stream_id: 6 });
  });

  it("keeps the server's refusal of an activation on screen", async () => {
    rules = [rule({ status: "DRAFT" })];
    await show();
    await press("Activate rule Up to 12");
    failNext = { status: 409, code: "CONFLICT", message: "An active or historically effective default progression rule already exists for this class and period." };
    await userEvent.click(dialog().getByRole("button", { name: "Activate rule" }));
    expect((await dialog().findByRole("alert")).textContent).toContain("default progression rule already exists");
    await waitFor(() => expect(reads.filter((r) => r.startsWith("/academic-progression-rules?")).length).toBeGreaterThan(1));
    expect(dialog().getByRole("alert")).toBeTruthy();
    expect(writes[0]).toMatchObject({ path: "/academic-progression-rules/7/activate", body: { expected_row_version: 2 } });
  });

  it("names retirement and cancellation by what will happen, and leaves history alone", async () => {
    rules = [rule(), rule({ id: 8, rule_name: "Future", effective_from: "2099-04-01" }), rule({ id: 9, rule_name: "Old", status: "RETIRED", effective_to: "2021-04-01" })];
    await show();
    expect(await screen.findByRole("button", { name: "Retire rule Up to 12" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Cancel rule Future" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /rule Old/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Edit/ })).toBeNull();
    await press("Retire rule Up to 12");
    expect(dialog().getByText(/stops applying from today/)).toBeTruthy();
    await userEvent.click(dialog().getByRole("button", { name: "Retire rule" }));
    await waitFor(() => expect(writes[0]).toMatchObject({ path: "/academic-progression-rules/7/retire" }));
  });

  it("asks the server which rule applies on a date", async () => {
    rules = [rule()];
    await show();
    await userEvent.selectOptions(await screen.findByLabelText("Class"), "3");
    await userEvent.clear(screen.getByLabelText("On date"));
    await userEvent.type(screen.getByLabelText("On date"), "2026-05-01");
    await press("Check");
    expect(await screen.findByText(/applies first/)).toBeTruthy();
    expect(reads).toContain("/academic-progression-rules/preview?config_id=9&source_class_id=3&as_of=2026-05-01");
  });

  it("is read-only without the progression permission, even for an academic manager", async () => {
    rules = [rule({ status: "DRAFT" })];
    await show(["academic.view", "academic.manage"]);
    expect(await screen.findByText("View only")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Add progression rule|rule Up to 12/ })).toBeNull();
  });
});
