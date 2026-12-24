// SCH-025 Campus facilities; SCH-035 academic Campus and facility associations; SCH-026 capacity plans.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CapacityPlans } from "@/components/academics/capacity-plans";
import { LocationAssociations, timing } from "@/components/academics/location-associations";
import { CampusFacilities } from "@/components/trusts/campus-facilities";
import type { Campus } from "@/lib/api/organizations";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const campus: Campus = { id: 3, organization_id: 9001, campus_code: "MAIN", name: "Main Campus", address_json: null, status: "ACTIVE", created_at: "2026-01-01T00:00:00", updated_at: "2026-01-01T00:00:00", row_version: 1 };
const building = (over = {}) => ({ id: 1, organization_id: 9001, campus_id: 3, building_code: "MAIN", name: "Main Block", description: null, status: "ACTIVE", row_version: 1, ...over });
const floor = (over = {}) => ({ id: 2, organization_id: 9001, campus_id: 3, building_id: 1, floor_code: "GF", label: "Ground floor", display_order: 0, status: "ACTIVE", row_version: 1, ...over });
const facility = (over = {}) => ({ id: 4, organization_id: 9001, campus_id: 3, building_id: 1, floor_id: 2, facility_code: "R101", name: "Room 101", facility_type: "CLASSROOM", description: null, physical_capacity: 40, status: "ACTIVE", row_version: 1, ...over });

const cfg = { id: 5, config_code: "CBSE", name: "CBSE 2026", version_number: 1, source_board_id: null, source_template_version_id: null, status: "ACTIVE", effective_from: "2026-04-01", effective_to: null, is_locked_for_history: false, row_version: 1 };
const detail = (locked = false) => ({
  config: { ...cfg, is_locked_for_history: locked },
  levels: [],
  streams: [],
  classes: [{ id: 6, name: "Class 6", class_code: "C6", display_order: 1, status: "ACTIVE", row_version: 1, level_id: null, department_id: null, department_name_snapshot: null, allows_streams: false, effective_from: null, effective_to: null }],
  sections: [{ id: 7, name: "Section A", section_code: "A", display_order: 1, status: "ACTIVE", row_version: 1, class_id: 6, stream_id: null, capacity: null, effective_from: null, effective_to: null }],
});
const year = { id: 40, year_code: "2026-27", name: "Year 2026-27", starts_on: "2026-04-01", ends_on: "2027-03-31", status: "ACTIVE", academic_config_id: 5, effective_timezone: "Asia/Kolkata", activated_at: "2026-04-01T00:00:00", row_version: 1 };
const assoc = (over = {}) => ({ id: 50, organization_id: 9001, school_id: 17, config_id: 5, target_kind: "CLASS", level_id: null, class_id: 6, stream_id: null, section_id: null, campus_id: 3, campus_code_snapshot: "MAIN", campus_name_snapshot: "Main Campus", is_primary: true, effective_from: "2026-04-01", effective_to: null, status: "ACTIVE", row_version: 1, ...over });
const fassoc = (over = {}) => ({ ...assoc(), id: 60, facility_id: 4, facility_code_snapshot: "R101", facility_name_snapshot: "Room 101", facility_type_snapshot: "CLASSROOM", facility_capacity_snapshot: 40, target_kind: "SECTION", class_id: null, section_id: 7, ...over });
const plan = (over = {}) => ({ id: 70, organization_id: 9001, school_id: 17, academic_year_id: 40, config_id: 5, scope_level: "SECTION", class_id: null, stream_id: null, section_id: 7, campus_id: null, revision_number: 1, supersedes_plan_id: null, planned_capacity: 40, approved_capacity: null, effective_from: "2026-04-01", effective_to: null, remarks: null, status: "DRAFT", approval_request_id: null, created_by_user_id: 1, approved_by_user_id: null, approved_at: null, row_version: 1, ...over });

let buildings: unknown[];
let floors: unknown[];
let facilities: unknown[];
let campusAssocs: unknown[];
let facilityAssocs: unknown[];
let plans: unknown[];
let locked: boolean;
let failNext: { status: number; message: string } | null;
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
const reads: string[] = [];

function stubApi() {
  writes.length = 0;
  reads.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const path = full.split("?")[0];
    const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
    if (path === "/auth/csrf") return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    if (method !== "GET") {
      writes.push({ method, path, body: JSON.parse(String(init.body)) });
      if (failNext) {
        const refusal = failNext;
        failNext = null;
        return reply(refusal.status, { code: "X", message: refusal.message, details: null });
      }
      if (/\/facilities$/.test(path)) return reply(201, facility({ id: 9 }));
      if (/\/capacity-plans$/.test(path)) return reply(201, plan({ id: 71 }));
      if (/\/revise$/.test(path)) return reply(201, plan({ id: 72, revision_number: 2, status: "DRAFT" }));
      return reply(200, plan());
    }
    reads.push(full);
    if (/\/campuses\/3\/buildings$/.test(path)) return reply(200, { items: buildings });
    if (/\/buildings\/\d+\/floors$/.test(path)) return reply(200, { items: floors });
    if (/\/campuses\/3\/facilities$/.test(path)) return reply(200, { items: facilities });
    if (/\/schools\/17\/campuses$/.test(path)) return reply(200, { items: [campus], total: 1, limit: 100, offset: 0 });
    if (/\/academic-configs$/.test(path)) return reply(200, { items: [cfg], total: 1, limit: 100, offset: 0 });
    if (/\/academic-configs\/5$/.test(path)) return reply(200, detail(locked));
    if (/\/campus-associations$/.test(path)) return reply(200, { items: campusAssocs });
    if (/\/facility-associations$/.test(path)) return reply(200, { items: facilityAssocs });
    if (/\/academic-years$/.test(path)) return reply(200, { items: [year], total: 1, limit: 100, offset: 0 });
    if (/\/capacity-plans$/.test(path)) return reply(200, { items: plans });
    if (/\/capacity-resolution$/.test(path))
      return reply(200, { academic_year_id: 40, as_of_date: "2026-12-20", inherited_aggregate_capacity: null, resolved_capacity: 38, source_kind: "APPROVED_PLAN", resolved_scope: "SECTION", approval_status: "APPROVED", is_authoritative: true, is_inherited: false, plan_id: 70, broader_approved_constraint: null, broader_approved_constraints: [], aggregate_advisory: null, physical_advisory: null });
    return reply(404, { code: "NOT_FOUND", message: "Not found.", details: null });
  });
}

beforeEach(() => {
  buildings = [building(), building({ id: 8, building_code: "OLD", name: "Old Block", status: "RETIRED" })];
  floors = [floor()];
  facilities = [facility(), facility({ id: 5, facility_code: "R102", name: "Room 102", status: "RETIRED" })];
  campusAssocs = [assoc()];
  facilityAssocs = [fassoc()];
  plans = [plan()];
  locked = false;
  failNext = null;
  stubApi();
});

const dialog = () => screen.getByRole("dialog");

describe("SCH-025 Campus facilities", () => {
  it("lists facilities with their location and capacity, and keeps retired ones as history", async () => {
    const user = userEvent.setup();
    render(<CampusFacilities organizationId={9001} campus={campus} canManage />);
    expect(await screen.findAllByText("Room 101")).not.toHaveLength(0);
    expect((await screen.findAllByText("Main Block · Ground floor")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("40 seats").length).toBeGreaterThan(0);
    expect(reads.some((r) => r.includes("/facilities") && r.includes("include_inactive"))).toBe(false);
    await user.click(screen.getByRole("checkbox", { name: /Show inactive and retired/ }));
    await waitFor(() => expect(reads.some((r) => r.includes("/facilities?include_inactive=true"))).toBe(true));
    expect((await screen.findAllByText("Room 102")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Edit facility Room 102" })).toBeNull();
    expect(screen.getAllByRole("button", { name: "Edit facility Room 101" }).length).toBeGreaterThan(0);
  });

  it("records a facility with the contract's fields and shows a duplicate refusal", async () => {
    const user = userEvent.setup();
    render(<CampusFacilities organizationId={9001} campus={campus} canManage />);
    await screen.findAllByText("Room 101");
    await user.click(screen.getByRole("button", { name: "Add facility" }));
    await user.click(within(dialog()).getByRole("button", { name: "Record facility" }));
    expect(within(dialog()).getByText("Enter a facility code, for example ROOM-101.")).toBeTruthy();
    await user.type(within(dialog()).getByLabelText(/^Facility code/), "lab-1");
    await user.type(within(dialog()).getByLabelText("Facility name"), "Physics lab");
    await user.clear(within(dialog()).getByLabelText(/^Facility type/));
    await user.type(within(dialog()).getByLabelText(/^Facility type/), "laboratory");
    await user.type(within(dialog()).getByLabelText(/^Physical capacity/), "0");
    await user.click(within(dialog()).getByRole("button", { name: "Record facility" }));
    expect(within(dialog()).getByText(/whole number of seats above zero/)).toBeTruthy();
    await user.clear(within(dialog()).getByLabelText(/^Physical capacity/));
    await user.type(within(dialog()).getByLabelText(/^Physical capacity/), "30");
    await user.selectOptions(within(dialog()).getByLabelText(/^Building/), "1");
    await waitFor(() => expect(within(dialog()).getByLabelText(/^Floor/)).toHaveProperty("disabled", false));
    await user.selectOptions(within(dialog()).getByLabelText(/^Floor/), "2");
    failNext = { status: 409, message: "facility_code already exists on this Campus." };
    await user.click(within(dialog()).getByRole("button", { name: "Record facility" }));
    expect(await within(dialog()).findByText(/facility_code already exists/)).toBeTruthy();
    expect(writes[0]).toMatchObject({
      method: "POST",
      body: { facility_code: "LAB-1", name: "Physics lab", facility_type: "LABORATORY", building_id: 1, floor_id: 2, physical_capacity: 30 },
    });
  });

  it("offers no controls without management permission or on an inactive Campus", async () => {
    const { unmount } = render(<CampusFacilities organizationId={9001} campus={campus} canManage={false} />);
    await screen.findAllByText("Room 101");
    expect(screen.queryByRole("button", { name: "Add facility" })).toBeNull();
    expect(screen.getByText(/needs the Campus management permission/)).toBeTruthy();
    unmount();
    render(<CampusFacilities organizationId={9001} campus={{ ...campus, status: "INACTIVE" }} canManage />);
    await screen.findAllByText("Room 101");
    expect(screen.queryByRole("button", { name: "Add facility" })).toBeNull();
    expect(screen.getByText(/This Campus is inactive/)).toBeTruthy();
  });
});

describe("SCH-035 academic Campus and facility associations", () => {
  it("derives current, scheduled, ended and retired from the server's dates", () => {
    expect(timing({ status: "ACTIVE", effective_from: "2026-04-01", effective_to: null }, "2026-12-20")[1]).toBe("Current");
    expect(timing({ status: "ACTIVE", effective_from: "2027-04-01", effective_to: null }, "2026-12-20")[1]).toBe("Scheduled");
    expect(timing({ status: "ACTIVE", effective_from: "2026-04-01", effective_to: "2026-12-20" }, "2026-12-20")[1]).toBe("Ended");
    expect(timing({ status: "RETIRED", effective_from: "2026-04-01", effective_to: null }, "2026-12-20")[1]).toBe("Retired");
  });

  it("records a Campus association for a class and an end date for it", async () => {
    const user = userEvent.setup();
    render(<LocationAssociations organizationId={9001} schoolId={17} canManage configId={5} onSelectConfig={() => {}} />);
    await screen.findAllByText(/Main Campus \(MAIN\)/);
    expect(screen.getAllByText("Current").length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: "Add Campus association" }));
    await user.click(within(dialog()).getByRole("button", { name: "Record association" }));
    expect(within(dialog()).getByText("Choose what this applies to.")).toBeTruthy();
    await user.selectOptions(within(dialog()).getByLabelText(/^Class/), "6");
    await waitFor(() => expect(within(dialog()).getByLabelText("Campus").querySelectorAll("option").length).toBeGreaterThan(1));
    await user.selectOptions(within(dialog()).getByLabelText("Campus"), "3");
    await user.click(within(dialog()).getByRole("button", { name: "Record association" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({
      path: "/organizations/9001/schools/17/academic-configs/5/campus-associations",
      body: { target_kind: "CLASS", class_id: 6, level_id: null, section_id: null, campus_id: 3, is_primary: true },
    });
  });

  it("ends and retires an association without deleting it, and shows a refusal", async () => {
    const user = userEvent.setup();
    render(<LocationAssociations organizationId={9001} schoolId={17} canManage configId={5} onSelectConfig={() => {}} />);
    await screen.findAllByText(/Main Campus \(MAIN\)/);
    await user.click(screen.getAllByRole("button", { name: /^End association for Class 6/ })[0]);
    await user.type(within(dialog()).getByLabelText("No longer applies from"), "2027-01-01");
    failNext = { status: 409, message: "End date falls outside the Campus assignment." };
    await user.click(within(dialog()).getByRole("button", { name: "End association" }));
    expect(await within(dialog()).findByText(/outside the Campus assignment/)).toBeTruthy();
    await user.click(within(dialog()).getByRole("button", { name: "End association" }));
    await waitFor(() => expect(writes.some((w) => w.path.endsWith("/campus-associations/50/end") && w.body.effective_to === "2027-01-01")).toBe(true));
  });

  it("is read-only on a configuration in use by an academic year", async () => {
    locked = true;
    render(<LocationAssociations organizationId={9001} schoolId={17} canManage configId={5} onSelectConfig={() => {}} />);
    await screen.findAllByText(/Main Campus \(MAIN\)/);
    expect(screen.queryByRole("button", { name: "Add Campus association" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Edit association/ })).toBeNull();
    expect(screen.getByText(/cannot be changed here/)).toBeTruthy();
  });

  it("states that associations are optional", async () => {
    campusAssocs = [];
    facilityAssocs = [];
    render(<LocationAssociations organizationId={9001} schoolId={17} canManage configId={5} onSelectConfig={() => {}} />);
    expect(await screen.findByText(/Associations are optional/)).toBeTruthy();
    expect((await screen.findAllByText("No Campus associations")).length).toBeGreaterThan(0);
  });
});

describe("SCH-026 capacity plans", () => {
  it("lists plans and records a draft with the contract's fields", async () => {
    const user = userEvent.setup();
    render(<CapacityPlans organizationId={9001} schoolId={17} canManage canApprove={false} />);
    expect((await screen.findAllByText("Class 6 · Section A")).length).toBeGreaterThan(0);
    await user.click(screen.getByRole("button", { name: "Add capacity plan" }));
    await user.click(within(dialog()).getByRole("button", { name: "Record draft" }));
    expect(within(dialog()).getByText("Choose what this plan applies to.")).toBeTruthy();
    await user.selectOptions(within(dialog()).getByLabelText("Section"), "7");
    await user.type(within(dialog()).getByLabelText("Planned seats"), "35");
    await user.click(within(dialog()).getByRole("button", { name: "Record draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({
      path: "/organizations/9001/schools/17/capacity-plans",
      body: { academic_year_id: 40, config_id: 5, scope_level: "SECTION", section_id: 7, class_id: null, planned_capacity: 35, campus_id: null },
    });
  });

  it("submits a draft at the version seen, with an optional reason", async () => {
    const user = userEvent.setup();
    plans = [plan({ status: "DRAFT", row_version: 3 })];
    render(<CapacityPlans organizationId={9001} schoolId={17} canManage canApprove={false} />);
    await user.click((await screen.findAllByRole("button", { name: /^Submit capacity plan/ }))[0]);
    await user.type(within(dialog()).getByLabelText(/^Reason/), "Intake grew");
    await user.click(within(dialog()).getByRole("button", { name: "Submit for approval" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: expect.stringMatching(/capacity-plans\/70\/submit$/), body: { expected_row_version: 3, reason: "Intake grew" } });
    expect(await screen.findByText(/submitted for approval/)).toBeTruthy();
  });

  it("offers approval and rejection of a pending plan only as the server allows, and links the request", async () => {
    const user = userEvent.setup();
    plans = [plan({ status: "PENDING_APPROVAL", approval_request_id: 3, row_version: 2 })];
    // The buttons follow the server's answer for this person, not the permission the screen knows of.
    const view = render(<CapacityPlans organizationId={9001} schoolId={17} canManage canApprove />);
    await screen.findAllByText("Awaiting approval");
    expect(screen.queryByRole("button", { name: /^Approve capacity plan/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Reject capacity plan/ })).toBeNull();
    expect(screen.getAllByRole("link", { name: /^View the approval request/ })[0].getAttribute("href")).toBe("/trusts/9001/approvals/3");
    view.unmount();
    plans = [plan({ status: "PENDING_APPROVAL", approval_request_id: 3, row_version: 2, may_approve: true, may_reject: true })];
    render(<CapacityPlans organizationId={9001} schoolId={17} canManage canApprove={false} />);
    await user.click((await screen.findAllByRole("button", { name: /^Reject capacity plan/ }))[0]);
    await user.type(within(dialog()).getByLabelText(/^Reason for rejecting/), "Over budget");
    await user.click(within(dialog()).getByRole("button", { name: "Reject capacity plan" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: expect.stringMatching(/capacity-plans\/70\/reject$/), body: { expected_row_version: 2, remarks: "Over budget" } });
    writes.length = 0;
    await user.click((await screen.findAllByRole("button", { name: /^Complete approval of capacity plan/ }))[0]);
    await user.click(within(dialog()).getByRole("button", { name: "Approve capacity plan" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: expect.stringMatching(/capacity-plans\/70\/approve$/), body: { expected_row_version: 2 } });
  });

  it("shows the server's refusal when an approval request is not yet decided", async () => {
    const user = userEvent.setup();
    plans = [plan({ status: "PENDING_APPROVAL", approval_request_id: 3, may_approve: true, may_reject: true })];
    render(<CapacityPlans organizationId={9001} schoolId={17} canManage canApprove />);
    failNext = { status: 409, message: "Linked ApprovalRequest must be APPROVED before finalizing approval." };
    await user.click((await screen.findAllByRole("button", { name: /^Complete approval of capacity plan/ }))[0]);
    await user.click(within(dialog()).getByRole("button", { name: "Approve capacity plan" }));
    expect(await within(dialog()).findByText(/must be APPROVED before finalizing/)).toBeTruthy();
  });

  it("revises an approved plan as a draft and keeps the approved one", async () => {
    const user = userEvent.setup();
    plans = [plan({ status: "APPROVED", approved_capacity: 40 })];
    render(<CapacityPlans organizationId={9001} schoolId={17} canManage canApprove />);
    await user.click((await screen.findAllByRole("button", { name: /^Revise capacity plan/ }))[0]);
    await user.clear(within(dialog()).getByLabelText("Planned seats"));
    await user.type(within(dialog()).getByLabelText("Planned seats"), "45");
    await user.click(within(dialog()).getByRole("button", { name: "Record draft revision" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: expect.stringMatching(/capacity-plans\/70\/revise$/), body: { planned_capacity: 45, expected_row_version: 1 } });
    expect(await screen.findByText(/Draft revision 2 recorded/)).toBeTruthy();
  });

  it("retires an approved plan only for someone who can approve capacity", async () => {
    plans = [plan({ status: "APPROVED", approved_capacity: 40 })];
    const { unmount } = render(<CapacityPlans organizationId={9001} schoolId={17} canManage canApprove={false} />);
    await screen.findAllByText("Approved");
    expect(screen.queryByRole("button", { name: /^Retire capacity plan/ })).toBeNull();
    unmount();
    render(<CapacityPlans organizationId={9001} schoolId={17} canManage canApprove />);
    expect((await screen.findAllByRole("button", { name: /^Retire capacity plan/ })).length).toBeGreaterThan(0);
  });

  it("shows the effective capacity exactly as the server resolves it", async () => {
    const user = userEvent.setup();
    render(<CapacityPlans organizationId={9001} schoolId={17} canManage={false} canApprove={false} />);
    await screen.findAllByText("Class 6 · Section A");
    expect(screen.queryByRole("button", { name: "Add capacity plan" })).toBeNull();
    await user.selectOptions(screen.getByLabelText("Resolve for"), "SECTION");
    await user.selectOptions(screen.getByLabelText("Part of the structure"), "7");
    await user.click(screen.getByRole("button", { name: "Show effective capacity" }));
    expect(await screen.findByText("38 seats")).toBeTruthy();
    expect(reads.some((r) => r.includes("/capacity-resolution?") && r.includes("section_id=7") && r.includes("academic_year_id=40"))).toBe(true);
    expect(screen.getByText("Yes: an approved plan")).toBeTruthy();
  });

  it("shows a backend validation refusal for a draft outside the year", async () => {
    const user = userEvent.setup();
    render(<CapacityPlans organizationId={9001} schoolId={17} canManage canApprove={false} />);
    await user.click(await screen.findByRole("button", { name: "Add capacity plan" }));
    await user.selectOptions(within(dialog()).getByLabelText("Applies to"), "SCHOOL");
    await user.type(within(dialog()).getByLabelText("Planned seats"), "200");
    failNext = { status: 422, message: "Capacity plan effective dates must fall within the academic year." };
    await user.click(within(dialog()).getByRole("button", { name: "Record draft" }));
    expect(await within(dialog()).findByText(/must fall within the academic year/)).toBeTruthy();
  });
});
