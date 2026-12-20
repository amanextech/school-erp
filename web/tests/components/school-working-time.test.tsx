// SCH-027 working patterns, School shifts and the server's working-day answer.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SchoolShifts, WorkingPatterns, standing } from "@/components/academics/working-time";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const campus = { id: 3, organization_id: 9001, campus_code: "MAIN", name: "Main Campus", address_json: null, status: "ACTIVE", created_at: "2026-01-01T00:00:00", updated_at: "2026-01-01T00:00:00", row_version: 1 };
const closed = { ...campus, id: 4, campus_code: "OLD", name: "Old Campus", status: "INACTIVE" };
const year = { id: 40, year_code: "2026-27", name: "Year 2026-27", starts_on: "2026-04-01", ends_on: "2027-03-31", status: "ACTIVE", academic_config_id: 5, effective_timezone: "Asia/Kolkata", activated_at: "2026-04-01T00:00:00", row_version: 1 };
const pattern = (over = {}) => ({ id: 10, organization_id: 9001, school_id: 17, campus_id: null, academic_year_id: null, pattern_code: "STD", revision_number: 1, name: "Standard week", pattern_type: "WEEKLY", weekdays_json: ["MON", "TUE", "WED", "THU", "FRI"], anchor_date: null, alternate_weekdays_json: null, week_of_month_rules_json: null, effective_from: "2026-04-01", effective_to: null, status: "ACTIVE", is_historical: false, historical_reason: null, row_version: 1, ...over });
const shift = (over = {}) => ({ id: 20, organization_id: 9001, school_id: 17, campus_id: null, shift_code: "MORN", revision_number: 1, name: "Morning shift", start_time_local: "07:30", end_time_local: "12:30", effective_from: "2026-04-01", effective_to: null, status: "ACTIVE", is_historical: false, historical_reason: null, row_version: 1, ...over });

let patterns: unknown[];
let shifts: unknown[];
let failNext: { status: number; message: string } | null;
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
const reads: string[] = [];

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-20T06:00:00Z"));
  patterns = [
    pattern(),
    pattern({ id: 11, pattern_code: "NEXT", name: "Next summer", status: "DRAFT", effective_from: "2027-04-01" }),
    pattern({ id: 12, pattern_code: "OLD", name: "Old week", status: "RETIRED", effective_from: "2025-04-01", effective_to: "2026-04-01" }),
    pattern({ id: 13, pattern_code: "HIST", name: "Recorded week", status: "RETIRED", is_historical: true, historical_reason: "Onboarding", effective_from: "2024-04-01", effective_to: "2025-04-01" }),
    pattern({ id: 14, pattern_code: "VOID", name: "Voided week", status: "CANCELLED" }),
  ];
  shifts = [shift(), shift({ id: 21, shift_code: "EVE", name: "Evening shift", start_time_local: "13:00", end_time_local: "17:00", status: "DRAFT", campus_id: 3 })];
  failNext = null;
  writes.length = 0;
  reads.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const path = full.split("?")[0];
    const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
    if (path === "/auth/csrf") return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: "2027-01-01T00:00:00" });
    if (path === "/auth/session") return reply(200, { id: 1 });
    if (method !== "GET") {
      writes.push({ method, path, body: JSON.parse(String(init.body)) });
      if (failNext) {
        const refusal = failNext;
        failNext = null;
        return reply(refusal.status, { code: "X", message: refusal.message, details: null });
      }
      return reply(method === "POST" && /(working-patterns|shifts)$/.test(path) ? 201 : 200, path.includes("shifts") ? shift() : pattern());
    }
    reads.push(full);
    if (/\/schools\/17\/working-patterns$/.test(path)) return reply(200, { items: patterns });
    if (/\/schools\/17\/shifts$/.test(path)) return reply(200, { items: shifts });
    if (/\/schools\/17\/campuses$/.test(path)) return reply(200, { items: [campus, closed], total: 2, limit: 100, offset: 0 });
    if (/\/academic-years$/.test(path)) return reply(200, { items: [year], total: 1, limit: 100, offset: 0 });
    if (/\/working-day-resolution$/.test(path))
      return reply(200, { target_date: "2026-12-25", timezone: "Asia/Kolkata", is_working_day: false, resolution_source: "CALENDAR_HOLIDAY", working_pattern_id: null, calendar_entry_id: 5, from_historical_record: false, operating_windows: [] });
    return reply(404, { code: "NOT_FOUND", message: "Not found.", details: null });
  });
});
afterEach(() => vi.useRealTimers());

const props = { organizationId: 9001, schoolId: 17, canManage: true, canRecordHistory: true };
const dialog = () => screen.getByRole("dialog");
const button = (name: string | RegExp) => screen.getAllByRole("button", { name })[0];

describe("SCH-027 where a record stands today", () => {
  const today = "2026-12-20";
  it("reads status together with the dates", () => {
    expect(standing(pattern(), today)[1]).toBe("Current");
    expect(standing(pattern({ effective_from: "2027-01-01" }), today)[1]).toBe("Scheduled");
    expect(standing(pattern({ status: "RETIRED", effective_to: "2027-01-01" }), today)[1]).toBe("Current, ending");
    expect(standing(pattern({ status: "RETIRED", effective_to: today }), today)[1]).toBe("Ended");
    expect(standing(pattern({ status: "DRAFT" }), today)[1]).toBe("Draft");
    expect(standing(pattern({ status: "CANCELLED" }), today)[1]).toBe("Withdrawn");
  });
});

describe("SCH-027 working patterns", () => {
  it("shows current and draft patterns, and keeps ended and withdrawn ones on request", async () => {
    const user = userEvent.setup();
    render(<WorkingPatterns {...props} />);
    expect((await screen.findAllByText("Standard week")).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Mon, Tue, Wed, Thu, Fri").length).toBeGreaterThan(0);
    expect(screen.queryByText("Old week")).toBeNull();
    expect(screen.queryByText("Voided week")).toBeNull();
    await user.click(screen.getByRole("checkbox", { name: /Show ended and withdrawn/ }));
    for (const name of ["Old week", "Recorded week", "Voided week"]) expect(screen.getAllByText(name).length).toBeGreaterThan(0);
    expect(screen.getAllByText("Recorded history").length).toBeGreaterThan(0);
    // Recorded history is corrected, never retired; a withdrawn record offers nothing.
    expect(screen.queryByRole("button", { name: "Retire Recorded week" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Voided week/ })).toBeNull();
  });

  it("records a week-of-month pattern for an active Campus only", async () => {
    const user = userEvent.setup();
    render(<WorkingPatterns {...props} />);
    await user.click(await screen.findByRole("button", { name: "Add working pattern" }));
    expect(within(dialog()).queryByRole("option", { name: "Old Campus" })).toBeNull();
    await user.click(within(dialog()).getByRole("button", { name: "Record draft" }));
    expect(within(dialog()).getByText("Enter a code.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await user.type(within(dialog()).getByLabelText("Code"), "SAT24");
    await user.type(within(dialog()).getByLabelText("Name"), "Second and fourth Saturday off");
    await user.selectOptions(within(dialog()).getByLabelText("Pattern"), "WEEK_OF_MONTH");
    await user.click(within(within(dialog()).getByRole("group", { name: "Working weekdays" })).getByRole("checkbox", { name: "Saturday" }));
    const weeks = within(dialog()).getByRole("group", { name: "Saturday of the month" });
    await user.click(within(weeks).getByRole("checkbox", { name: "1st" }));
    await user.click(within(weeks).getByRole("checkbox", { name: "3rd" }));
    await user.selectOptions(within(dialog()).getByLabelText(/^Campus/), "3");
    await user.type(within(dialog()).getByLabelText("From"), "2027-04-01");
    await user.click(within(dialog()).getByRole("button", { name: "Record draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({
      method: "POST",
      path: "/organizations/9001/schools/17/working-patterns",
      body: { pattern_code: "SAT24", pattern_type: "WEEK_OF_MONTH", weekdays: ["MON", "TUE", "WED", "THU", "FRI", "SAT"], week_of_month_rules: { SAT: [1, 3] }, campus_id: 3, academic_year_id: null, effective_from: "2027-04-01", effective_to: null, historical: false },
    });
  });

  it("sends an alternating-week pattern with its anchor date", async () => {
    const user = userEvent.setup();
    render(<WorkingPatterns {...props} />);
    await user.click(await screen.findByRole("button", { name: "Add working pattern" }));
    await user.type(within(dialog()).getByLabelText("Code"), "ALT");
    await user.type(within(dialog()).getByLabelText("Name"), "Alternate Saturdays");
    await user.selectOptions(within(dialog()).getByLabelText("Pattern"), "ALTERNATING_WEEKS");
    await user.type(within(dialog()).getByLabelText("From"), "2027-04-01");
    await user.click(within(dialog()).getByRole("button", { name: "Record draft" }));
    expect(within(dialog()).getByText("Enter a date in the first week of the cycle.")).toBeTruthy();
    await user.type(within(dialog()).getByLabelText("First week starts"), "2027-04-05");
    await user.click(within(within(dialog()).getByRole("group", { name: "Weekdays in the other week" })).getByRole("checkbox", { name: "Saturday" }));
    await user.click(within(dialog()).getByRole("button", { name: "Record draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ pattern_type: "ALTERNATING_WEEKS", anchor_date: "2027-04-05", alternate_weekdays: ["MON", "TUE", "WED", "THU", "FRI", "SAT"] });
  });

  it("activates, retires and withdraws at the version on screen, and shows the server's refusal", async () => {
    const user = userEvent.setup();
    render(<WorkingPatterns {...props} />);
    await screen.findAllByText("Standard week");
    failNext = { status: 409, message: "An overlapping ACTIVE or historically effective working pattern exists at this scope level." };
    await user.click(button("Activate Next summer"));
    await user.click(within(dialog()).getByRole("button", { name: "Activate" }));
    expect(await within(dialog()).findByText(/overlapping ACTIVE/)).toBeTruthy();
    await user.click(within(dialog()).getByRole("button", { name: "Close" }));
    await user.click(button("Retire Standard week"));
    await user.type(within(dialog()).getByLabelText(/^No longer applies from/), "2027-04-01");
    await user.click(within(dialog()).getByRole("button", { name: "Retire" }));
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1]).toMatchObject({ path: "/organizations/9001/schools/17/working-patterns/10/retire", body: { expected_row_version: 1, effective_to: "2027-04-01" } });
  });

  it("voids recorded history only with a reason", async () => {
    const user = userEvent.setup();
    render(<WorkingPatterns {...props} />);
    await user.click(await screen.findByRole("checkbox", { name: /Show ended and withdrawn/ }));
    await user.click(button("Void Recorded week"));
    await user.click(within(dialog()).getByRole("button", { name: "Void record" }));
    expect(writes).toHaveLength(0);
    await user.type(within(dialog()).getByLabelText("Reason for the correction"), "Wrong weekdays");
    await user.click(within(dialog()).getByRole("button", { name: "Void record" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/organizations/9001/schools/17/working-patterns/13/void-historical", body: { expected_row_version: 1, change_reason: "Wrong weekdays" } });
  });

  it("offers recording past history only to a School administrator", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<WorkingPatterns {...props} canRecordHistory={false} />);
    await user.click(await screen.findByRole("button", { name: "Add working pattern" }));
    expect(within(dialog()).queryByRole("checkbox", { name: /past record/ })).toBeNull();
    unmount();
    render(<WorkingPatterns {...props} />);
    await user.click(await screen.findByRole("button", { name: "Add working pattern" }));
    await user.click(within(dialog()).getByRole("checkbox", { name: /past record/ }));
    expect(within(dialog()).getByLabelText("Why it is being recorded")).toBeTruthy();
  });

  it("shows the server's answer for a date and Campus, without deciding it itself", async () => {
    const user = userEvent.setup();
    render(<WorkingPatterns {...props} canManage={false} />);
    await user.selectOptions(await screen.findByLabelText("Resolve for Campus"), "3");
    await user.clear(screen.getByLabelText("Date"));
    await user.type(screen.getByLabelText("Date"), "2026-12-25");
    await user.click(screen.getByRole("button", { name: "Check working day" }));
    expect(await screen.findByText(/not a working day/)).toBeTruthy();
    expect(screen.getByText(/holiday or vacation in the academic calendar/i)).toBeTruthy();
    expect(reads.some((r) => r.endsWith("/working-day-resolution?target_date=2026-12-25&campus_id=3"))).toBe(true);
  });

  it("lets a viewer read but not change", async () => {
    render(<WorkingPatterns {...props} canManage={false} canRecordHistory={false} />);
    await screen.findAllByText("Standard week");
    expect(screen.queryByRole("button", { name: /Add|Edit|Retire|Activate|Withdraw|Void/ })).toBeNull();
  });
});

describe("SCH-FE-027-R1 Campus reassignment", () => {
  const earlier = { campus_id: 3, assignment_state: "ENDED", assignment_ends_on: "2026-10-01", superseded_by_reassignment: true };
  const guidance = /Main Campus has a newer assignment to this School/;

  it("reads a Campus pattern against the assignment it was set up under", () => {
    const today = "2026-12-20";
    expect(standing(pattern({ assignment_state: "ENDED" }), today)[1]).toBe("Assignment ended");
    expect(standing(pattern({ assignment_state: "NONE", status: "DRAFT" }), today)[1]).toBe("Not in effect");
    expect(standing(pattern({ assignment_state: "CURRENT", assignment_ends_on: "2027-01-01" }), today)[1]).toBe("Current, ending");
  });

  it("says the Campus needs its own pattern, and keeps the earlier one as history", async () => {
    const user = userEvent.setup();
    patterns = [pattern(), pattern({ id: 30, name: "Old Campus week", pattern_code: "WEST", ...earlier })];
    render(<WorkingPatterns {...props} />);
    expect(await screen.findByText(guidance)).toBeTruthy();
    expect(screen.getByText(/Add and activate a pattern for it/)).toBeTruthy();
    expect(screen.queryByText("Old Campus week")).toBeNull();
    await user.click(screen.getByRole("checkbox", { name: /Show ended and withdrawn/ }));
    expect(screen.getAllByText("Assignment ended").length).toBeGreaterThan(0);
    expect(screen.getAllByText("1 Apr 2026 to before 1 Oct 2026").length).toBeGreaterThan(0);
  });

  it("stops saying so once the current assignment has a pattern, and gives a viewer no instruction", async () => {
    patterns = [pattern({ id: 30, name: "Old Campus week", ...earlier }), pattern({ id: 31, name: "New Campus week", campus_id: 3, assignment_state: "CURRENT" })];
    const { unmount } = render(<WorkingPatterns {...props} />);
    await screen.findAllByText("New Campus week");
    expect(screen.queryByText(guidance)).toBeNull();
    unmount();
    patterns = [pattern({ id: 30, name: "Old Campus week", ...earlier })];
    render(<WorkingPatterns {...props} canManage={false} canRecordHistory={false} />);
    expect(await screen.findByText(guidance)).toBeTruthy();
    expect(screen.queryByText(/Add and activate/)).toBeNull();
  });

  it("says so while the earlier assignment is still running and the new one is ahead", async () => {
    patterns = [pattern({ id: 30, name: "Campus week", campus_id: 3, assignment_state: "CURRENT", assignment_ends_on: "2027-02-01", superseded_by_reassignment: true })];
    render(<WorkingPatterns {...props} />);
    expect(await screen.findByText(guidance)).toBeTruthy();
    expect(screen.getAllByText("Current, ending").length).toBeGreaterThan(0);
  });

  it("offers only withdrawal for a draft left from an earlier assignment", async () => {
    patterns = [pattern({ id: 32, name: "Stale draft", status: "DRAFT", campus_id: 3, assignment_state: "NONE", superseded_by_reassignment: true })];
    render(<WorkingPatterns {...props} />);
    await screen.findAllByText("Stale draft");
    expect(screen.queryByRole("button", { name: /Activate Stale draft|Edit Stale draft/ })).toBeNull();
    expect(button("Withdraw Stale draft")).toBeTruthy();
  });
});

describe("SCH-027 School shifts", () => {
  it("lists shifts with their hours and Campus, in IST with no time-zone choice", async () => {
    render(<SchoolShifts {...props} />);
    expect((await screen.findAllByText("07:30 – 12:30")).length).toBeGreaterThan(0);
    expect((await screen.findAllByText("Main Campus")).length).toBeGreaterThan(0);
    expect(screen.getByText(/Indian Standard Time/)).toBeTruthy();
    expect(screen.queryByLabelText(/time ?zone/i)).toBeNull();
  });

  it("refuses an end time that is not after the start, then records the shift", async () => {
    const user = userEvent.setup();
    render(<SchoolShifts {...props} />);
    await user.click(await screen.findByRole("button", { name: "Add shift" }));
    await user.type(within(dialog()).getByLabelText("Code"), "NOON");
    await user.type(within(dialog()).getByLabelText("Name"), "Noon shift");
    await user.type(within(dialog()).getByLabelText("Starts at"), "12:00");
    await user.type(within(dialog()).getByLabelText("Ends at"), "11:00");
    await user.type(within(dialog()).getByLabelText("From"), "2027-04-01");
    await user.type(within(dialog()).getByLabelText(/^Until/), "2027-04-01");
    await user.click(within(dialog()).getByRole("button", { name: "Record draft" }));
    expect(within(dialog()).getByText("The end time must be later than the start time.")).toBeTruthy();
    expect(within(dialog()).getByText("This must be after the first day.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await user.clear(within(dialog()).getByLabelText("Ends at"));
    await user.type(within(dialog()).getByLabelText("Ends at"), "17:00");
    await user.clear(within(dialog()).getByLabelText(/^Until/));
    await user.click(within(dialog()).getByRole("button", { name: "Record draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ shift_code: "NOON", start_time_local: "12:00", end_time_local: "17:00", campus_id: null, effective_to: null });
  });

  it("amends a draft, clearing its Campus with the contract's flag", async () => {
    const user = userEvent.setup();
    render(<SchoolShifts {...props} />);
    await screen.findAllByText("Evening shift");
    await user.click(button("Edit Evening shift"));
    await user.selectOptions(within(dialog()).getByLabelText(/^Campus/), "");
    await user.click(within(dialog()).getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ method: "PATCH", path: "/organizations/9001/schools/17/shifts/21", body: { expected_row_version: 1, clear_campus: true } });
  });
});

describe("SCH-FE-027-R2 shifts after a Campus reassignment", () => {
  const notice = /Main Campus has a newer assignment to this School\. Earlier Campus shifts do not carry over/;
  const leftover = (over = {}) => shift({ id: 30, shift_code: "WEST", name: "Campus morning", campus_id: 3, assignment_state: "CURRENT", assignment_ends_on: "2027-02-01", superseded_by_reassignment: true, ...over });

  it("explains that the earlier Campus shift does not carry over, with the action only for a manager", async () => {
    shifts = [leftover()];
    render(<SchoolShifts {...props} />);
    expect((await screen.findByText(notice)).textContent).toContain("Add and activate a shift");
    expect(screen.getAllByText("Current, ending").length).toBeGreaterThan(0);
  });

  it("offers a viewer no action wording", async () => {
    shifts = [leftover()];
    render(<SchoolShifts {...props} canManage={false} canRecordHistory={false} />);
    expect((await screen.findByText(notice)).textContent).not.toContain("Add and activate");
  });

  it("stops explaining once the new assignment has its own shift", async () => {
    shifts = [leftover(), shift({ id: 31, shift_code: "WEST2", name: "New morning", campus_id: 3, assignment_state: "CURRENT", superseded_by_reassignment: false })];
    render(<SchoolShifts {...props} />);
    await screen.findAllByText("New morning");
    expect(screen.queryByText(notice)).toBeNull();
  });

  it("offers only withdrawal for a draft left from an earlier assignment", async () => {
    shifts = [leftover({ status: "DRAFT", assignment_state: "ENDED", assignment_ends_on: "2026-06-01" })];
    render(<SchoolShifts {...props} />);
    await userEvent.click(await screen.findByRole("checkbox", { name: "Show ended and withdrawn records" }));
    expect((await screen.findAllByText("Assignment ended")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: /^(Edit|Activate) / })).toBeNull();
    expect(screen.queryAllByRole("button", { name: "Withdraw Campus morning" }).length).toBeGreaterThan(0);
  });
});
