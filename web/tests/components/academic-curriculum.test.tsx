import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AcademicSetup } from "@/components/academics/academic-setup";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const config = {
  id: 9, config_code: "STD", name: "Standard", version_number: 1, source_board_id: null, source_template_version_id: null,
  status: "DRAFT", effective_from: "2026-04-01", effective_to: null, is_locked_for_history: false, row_version: 3,
};
const unit = { display_order: 1, status: "ACTIVE", row_version: 1, effective_from: null, effective_to: null };
const classes = [
  { ...unit, id: 3, class_code: "C10", name: "Class 10", level_id: null, department_id: null, department_name_snapshot: null, allows_streams: false },
  { ...unit, id: 4, class_code: "C11", name: "Class 11", level_id: null, department_id: null, department_name_snapshot: null, allows_streams: true },
];
const streams = [{ ...unit, id: 6, stream_code: "SCI", name: "Science", department_id: null, department_name_snapshot: null }];
const medium = { id: 5, medium_code: "GUJ", name: "Gujarati", description: null, is_default: true, status: "ACTIVE", row_version: 2 };
const subject = { id: 8, subject_code: "HIN", name: "Hindi", category: "LANGUAGE", description: null, department_id: null, status: "ACTIVE", row_version: 4 };
const offering = {
  id: 11, subject_id: 8, subject_code_snapshot: "HIN", subject_name_snapshot: "Hindi (as recorded)", level_id: null, class_id: 3,
  stream_id: null, section_id: null, offering_type: "ELECTIVE", display_order: 1, status: "ACTIVE", row_version: 1,
};
const group = { id: 12, group_code: "SET", name: "Core set", group_kind: "MANDATORY_SET", class_id: null, stream_id: null, min_select: 1, max_select: 1, display_order: 1, status: "ACTIVE", row_version: 1, items: [] as { id: number; offering_id: number; display_order: number; status: string }[] };
const member = { id: 31, offering_id: 11, display_order: 1, status: "ACTIVE" };

let locked = false;
let failNext: string | null = null;
let members: (typeof member)[] = [];
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
const reads: string[] = [];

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
      writes.push({ method, path: bare, body: init.body ? JSON.parse(String(init.body)) : {} });
      if (failNext) {
        const message = failNext;
        failNext = null;
        return reply(409, { code: "CONFLICT", message, details: null });
      }
      if (bare.includes("/items/")) members = [];
      return reply(200, { ...medium, ...group, name: "Saved", status: "ACTIVE" });
    }
    reads.push(route);
    const current = { ...config, is_locked_for_history: locked };
    if (bare === "/academic-boards") return reply(200, { items: [] });
    if (bare === "/academic-configs") return reply(200, { items: [current], total: 1, limit: 100, offset: 0 });
    if (bare === "/academic-configs/9") return reply(200, { config: current, levels: [], streams, classes, sections: [] });
    if (bare === "/teaching-mediums") return reply(200, { items: [medium] });
    if (bare === "/subjects") return reply(200, { items: [subject, { ...subject, id: 9, subject_code: "MTH", name: "Mathematics", category: "CORE", status: "RETIRED" }] });
    if (bare === "/academic-departments") return reply(200, { items: [] });
    if (bare === "/academic-configs/9/medium-assignments")
      return reply(200, { items: [{ id: 2, medium_id: 5, medium_code_snapshot: "GUJ", medium_name_snapshot: "Gujarati (old)", target_kind: "CONFIG", class_id: null, stream_id: null, section_id: null, is_primary: true, status: "ACTIVE", row_version: 1 }] });
    if (bare === "/academic-configs/9/effective-mediums") return reply(200, { source_level: "CONFIG", mediums: [medium] });
    if (bare === "/academic-configs/9/curriculum-offerings") return reply(200, { items: [offering] });
    if (bare === "/academic-configs/9/subject-groups") return reply(200, { items: [{ ...group, items: members }] });
    return reply(404, { code: "NOT_FOUND", message: "no" });
  });
}

async function show(tab: string, permissions: string[] = ["academic.view", "academic.manage"]) {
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
  await userEvent.click(screen.getByRole("tab", { name: tab }));
}

const dialog = () => within(screen.getByRole("dialog"));
const press = async (name: string | RegExp) => userEvent.click(await screen.findByRole("button", { name }));
const pick = (label: string | RegExp, value: string) => userEvent.selectOptions(dialog().getByLabelText(label), value);
const type = (label: string | RegExp, value: string) => userEvent.type(dialog().getByLabelText(label), value);
const submit = (name: string) => userEvent.click(dialog().getByRole("button", { name }));

beforeEach(() => {
  locked = false;
  failNext = null;
  members = [];
  stubApi();
});
afterEach(() => vi.unstubAllGlobals());

describe("Teaching mediums (SCH-023)", () => {
  it("adds any language as a medium and shows the server's duplicate refusal", async () => {
    await show("Teaching mediums");
    await press("Add teaching medium");
    await type("Medium code", "MAR");
    await type("Medium name", "Marathi");
    failNext = "medium_code already exists in this School.";
    await submit("Add medium");
    expect((await dialog().findByRole("alert")).textContent).toContain("already exists");
    await submit("Add medium");
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1]).toMatchObject({ method: "POST", path: "/teaching-mediums", body: { medium_code: "MAR", name: "Marathi", is_default: false, description: null } });
  });

  it("amends and deactivates with the row version", async () => {
    await show("Teaching mediums");
    await press("Edit Gujarati");
    await submit("Save changes");
    await waitFor(() => expect(writes[0]).toMatchObject({ method: "PATCH", path: "/teaching-mediums/5", body: { expected_row_version: 2, description: "", is_default: true } }));
    await press("Deactivate Gujarati");
    await submit("Deactivate medium");
    await waitFor(() => expect(writes[1]?.body).toEqual({ expected_row_version: 2, status: "INACTIVE" }));
  });

  it("assigns a medium to a class and asks the server which applies", async () => {
    await show("Teaching mediums");
    await press("Assign a medium");
    await pick("Medium", "5");
    await pick("Applies to", "CLASS");
    await pick("Which class", "4");
    await submit("Assign medium");
    await waitFor(() => expect(writes[0]).toMatchObject({ path: "/academic-configs/9/medium-assignments", body: { medium_id: 5, target_kind: "CLASS", class_id: 4, stream_id: null, section_id: null } }));
    await userEvent.selectOptions(screen.getByLabelText("Check a class"), "3");
    await press("Check medium");
    expect(await screen.findByText(/Applies: Gujarati \(set for the whole configuration\)/)).toBeTruthy();
    expect(reads).toContain("/academic-configs/9/effective-mediums?class_id=3");
  });

  it("keeps the recorded name and offers no change in a configuration in use", async () => {
    locked = true;
    await show("Teaching mediums");
    expect(await screen.findByText("Gujarati (old)")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Assign a medium|^Remove / })).toBeNull();
  });
});

describe("Subjects and curriculum (SCH-024)", () => {
  it("filters the subject master and creates a subject", async () => {
    await show("Subjects");
    await screen.findByText("Hindi");
    await userEvent.selectOptions(screen.getByLabelText("Status filter"), "RETIRED");
    expect(screen.queryByText("Hindi")).toBeNull();
    expect(screen.getByText("Mathematics")).toBeTruthy();
    await press("Add subject");
    await type("Subject code", "SKT");
    await type("Subject name", "Sanskrit");
    await pick("Category", "LANGUAGE");
    await submit("Add subject");
    await waitFor(() => expect(writes[0]).toMatchObject({ path: "/subjects", body: { subject_code: "SKT", category: "LANGUAGE", department_id: null } }));
  });

  it("creates an offering with only the chosen scope", async () => {
    await show("Curriculum");
    expect(await screen.findByText("Hindi (as recorded) (HIN)")).toBeTruthy();
    await press("Add offering");
    await pick("Subject", "8");
    expect(within(dialog().getByLabelText("Subject")).queryByRole("option", { name: /Mathematics/ })).toBeNull();
    await pick(/^Class/, "3");
    expect(dialog().queryByLabelText(/^Stream/)).toBeNull();
    await pick(/^Class/, "4");
    await pick(/^Stream/, "6");
    await pick("Offering type", "ELECTIVE");
    await submit("Add offering");
    await waitFor(() => expect(writes[0]).toMatchObject({ path: "/academic-configs/9/curriculum-offerings", body: { subject_id: 8, level_id: null, class_id: 4, stream_id: 6, section_id: null, offering_type: "ELECTIVE" } }));
  });

  it("creates a group, refuses bad bounds, and offers only compulsory subjects to a compulsory set", async () => {
    await show("Curriculum");
    await press("Add subject group");
    await type("Group code", "EL1");
    await type("Group name", "Electives");
    await userEvent.clear(dialog().getByLabelText("At least"));
    await type("At least", "2");
    await submit("Add group");
    expect(await dialog().findByText(/at most not below at least/)).toBeTruthy();
    await userEvent.clear(dialog().getByLabelText("At most"));
    await type("At most", "3");
    await submit("Add group");
    await waitFor(() => expect(writes[0]?.body).toMatchObject({ group_code: "EL1", group_kind: "ELECTIVE_GROUP", min_select: 2, max_select: 3 }));
    await press("Add subject to Core set");
    expect(dialog().getByText(/No other eligible offering/)).toBeTruthy();
  });

  it("shows members and removes one after confirmation, showing a refusal first", async () => {
    members = [member];
    await show("Curriculum");
    const list = await screen.findByRole("list", { name: "Members of Core set" });
    expect(list.textContent).toContain("Hindi (as recorded) (HIN)");
    expect(list.textContent).toContain("Elective · Class 10");
    await press("Remove Hindi (as recorded) (HIN) from Core set");
    failNext = "Cannot remove item because the group requires at least 1 active item(s).";
    await submit("Remove from group");
    expect((await dialog().findByRole("alert")).textContent).toContain("at least 1");
    await submit("Remove from group");
    await waitFor(() => expect(writes[1]).toMatchObject({ method: "POST", path: "/academic-configs/9/subject-groups/12/items/31/retire" }));
    expect(await screen.findByText("No subjects yet")).toBeTruthy();
    expect(screen.getByText("Hindi (as recorded) (HIN) removed from Core set.")).toBeTruthy();
  });

  it("does not offer a current member again", async () => {
    members = [member];
    await show("Curriculum");
    await screen.findByRole("list", { name: "Members of Core set" });
    await press("Add subject to Core set");
    expect(dialog().getByText(/No other eligible offering/)).toBeTruthy();
  });

  it.each([["a viewer", ["academic.view"], false], ["a configuration in use", ["academic.view", "academic.manage"], true]])("shows members without removal to %s", async (_who, permissions, inUse) => {
    members = [member];
    locked = inUse;
    await show("Curriculum", permissions);
    expect(await screen.findByRole("list", { name: "Members of Core set" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Remove / })).toBeNull();
  });

  it("is read-only for a viewer", async () => {
    await show("Curriculum", ["academic.view"]);
    expect((await screen.findAllByText("Read only")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: /^Add |^Edit |^Retire / })).toBeNull();
  });
});
