import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { EffectiveAccessView } from "@/components/access/effective-access";
import { PersonalOverrides } from "@/components/access/overrides";
import { TeachingAssignments } from "@/components/teaching/assignments";
import { MyStudentProfile } from "@/components/teaching/teacher";

import { mockApi, renderInTrust } from "../support/harness";
import { ALL_PERMISSIONS } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const AT = "2026-04-01T00:00:00Z";
const schools = new Map([[1, "Alpha"]]);

const override = (id: number, effect: "ALLOW" | "DENY", code: string) => ({
  id,
  organization_id: 9001,
  membership_id: 2,
  permission_code: code,
  effect,
  scope_type: "TENANT",
  school_id: null,
  resource_id: null,
  status: "ACTIVE",
  effective_state: "ACTIVE",
  starts_at: AT,
  ends_at: null,
  reason: `Reason ${id}`,
  granted_by_user_id: 501,
  revocation_reason: null,
  row_version: 4,
});

const item = (permission_code: string, extra: Record<string, unknown>) => ({
  permission_code,
  allowed: false,
  decision: "DENY",
  role_sources: [],
  allow_overrides: [],
  deny_overrides: [],
  delegations: [],
  blocked_reasons: [],
  independent_allowed: false,
  record_restricted: false,
  entitlement: null,
  authority_level: "TRUST",
  school_ids: [],
  ...extra,
});

describe("Individual access", () => {
  it("lists additions and restrictions and revokes one with a reason and its version", async () => {
    const api = mockApi();
    const route = "GET /organizations/9001/members/2/permission-overrides";
    api.reply(route, 200, {
      items: [override(1, "ALLOW", "membership.view"), override(2, "DENY", "role.view")],
      total: 2,
    });
    renderInTrust(
      <PersonalOverrides organizationId={9001} membershipId={2} personName="Clerk" schools={schools} onChanged={() => {}} />,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Revoke role.view" }));
    const dialog = within(screen.getByRole("dialog", { name: "Lift this restriction?" }));
    await userEvent.click(dialog.getByRole("button", { name: "Lift restriction" }));
    expect(dialog.getByText("Give a reason.")).toBeTruthy();
    expect(api.writes()).toHaveLength(0);
    await userEvent.type(dialog.getByLabelText("Reason"), "Duty over");
    await userEvent.click(dialog.getByRole("button", { name: "Lift restriction" }));
    await vi.waitFor(() => expect(api.writes()[0].body).toEqual({ expected_row_version: 4, reason: "Duty over" }));
  });

  it("offers no change to the signed-in person's own permissions", async () => {
    const api = mockApi();
    api.reply("GET /organizations/9001/members/1/permission-overrides", 200, {
      items: [override(1, "ALLOW", "membership.view")],
      total: 1,
    });
    renderInTrust(
      <PersonalOverrides organizationId={9001} membershipId={1} personName="Me" schools={schools} onChanged={() => {}} />,
    );
    expect(await screen.findByText(/cannot grant or restrict your own/)).toBeTruthy();
    expect(await screen.findByText("Reason 1")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Revoke|Amend|Add permission/ })).toBeNull();
  });

  it("shows the server's outcome and sources without recalculating, and filters", async () => {
    const api = mockApi();
    api.reply("GET /organizations/9001/members/2/effective-access-inventory", 200, {
      membership_id: 2,
      school_id: null,
      total: 3,
      items: [
        item("membership.view", {
          allowed: true,
          independent_allowed: true,
          role_sources: [{ assignment_id: 101, scope_type: "TENANT", school_id: null, ends_at: null }],
        }),
        // A role source exists, but the server says it is not allowed: the restriction is shown.
        item("role.view", {
          role_sources: [{ assignment_id: 101, scope_type: "TENANT", school_id: null, ends_at: null }],
          deny_overrides: [{ override_id: 2, scope_type: "TENANT", school_id: null, ends_at: null, reason: "Held back" }],
        }),
        item("audit.view", {}),
        item("organization.view", { school_ids: [1], authority_level: "NONE" }),
      ],
      resource_authority: [],
      approval_delegations: [],
      conditional_authority: [],
    });
    renderInTrust(
      <EffectiveAccessView organizationId={9001} membershipId={2} schools={schools} assignments={[]} roles={[]} version={0} />,
    );
    expect(await screen.findByText("Restricted", { selector: "span" })).toBeTruthy();
    expect(screen.getByText(/Personal restriction/).textContent).toContain("Held back");
    expect(screen.getByText(/Showing 3 permissions/)).toBeTruthy();
    expect(screen.getByText("Allowed in named Schools")).toBeTruthy();
    await userEvent.selectOptions(screen.getByLabelText("Outcome"), "restricted");
    expect(screen.getByText(/Showing 1 permissions/)).toBeTruthy();
  });
});

describe("Effective access in one School", () => {
  it("names that School as the scope", async () => {
    const api = mockApi();
    api.reply("GET /organizations/9001/members/2/effective-access-inventory", 200, {
      membership_id: 2,
      school_id: 1,
      total: 1,
      items: [item("membership.view", { allowed: true, authority_level: "SCHOOL" })],
      resource_authority: [],
      approval_delegations: [],
      conditional_authority: [],
    });
    renderInTrust(
      <EffectiveAccessView organizationId={9001} membershipId={2} schoolId={1} schools={schools} assignments={[]} roles={[]} version={0} />,
    );
    expect((await screen.findByText(/membership\.view ·/)).textContent).toContain("Alpha");
  });
});

describe("Teaching", () => {
  // The synthetic super administrator, in this file only, also holds the teaching permissions.
  ALL_PERMISSIONS.push("teaching_assignment.view", "teaching_assignment.manage");

  const row = (id: number, state: string, name: string) => ({
    id,
    school_id: 1,
    membership_id: 2,
    teacher_name: name,
    staff_active: true,
    academic_year_id: 1,
    responsibility: "CLASS_TEACHER",
    class_id: 5,
    section_id: null,
    subject_id: null,
    starts_on: "2026-04-01",
    ends_on: "2027-03-31",
    status: "ACTIVE",
    state,
    reason: "Allocation",
    end_code: null,
    end_reason: null,
    row_version: 2,
  });

  it("offers End for current and Cancel for scheduled assignments only", async () => {
    const api = mockApi();
    api.reply("GET /organizations/9001/schools/1/teaching-assignments", 200, {
      items: [row(1, "CURRENT", "Current Teacher"), row(2, "SCHEDULED", "Later Teacher"), row(3, "ENDED", "Past Teacher")],
      total: 3,
    });
    api.reply("GET /organizations/9001/schools/1/teaching-staff", 200, { items: [], total: 0 });
    renderInTrust(<TeachingAssignments organizationId={9001} schoolId={1} />);
    expect(await screen.findByText("Past Teacher")).toBeTruthy();
    expect(screen.getByRole("button", { name: "End Current Teacher Class teacher" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Cancel Later Teacher Class teacher" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /(End|Cancel) Past Teacher/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "End Later Teacher Class teacher" })).toBeNull();
  });

  it("shows why a guardian's contact is withheld, and never a number the server did not send", async () => {
    const api = mockApi();
    navigation.params = { schoolId: "1", studentId: "8" };
    api.reply("GET /organizations/9001/schools/1/my-students/8", 200, {
      student_id: 8,
      full_name: "Asha Synthetic",
      preferred_name: null,
      date_of_birth: "2014-05-02",
      gender: "FEMALE",
      admission_no: null,
      academic_year_id: 1,
      class_id: 5,
      class_name: "Class 7",
      section_id: null,
      section_name: null,
      subjects: [],
      teachers: [],
    });
    api.reply("GET /organizations/9001/schools/1/my-students/8/guardians", 200, {
      items: [
        { name: "Parent One", relationship_type: "MOTHER", mobile_number: null, email: null, contact_status: "RESTRICTED" },
        { name: "Parent Two", relationship_type: "FATHER", mobile_number: "+919800000001", email: null, contact_status: "AVAILABLE" },
      ],
    });
    renderInTrust(<MyStudentProfile />);
    expect(await screen.findByText("Contact restricted")).toBeTruthy();
    expect(screen.getByText("+919800000001")).toBeTruthy();
  });
});
