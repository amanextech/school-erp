import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SchoolCampuses } from "@/components/trusts/school-campuses";
import SchoolProfilePage from "@/app/(workspace)/trusts/[trustId]/schools/[schoolId]/page";
import ApprovalDetailPage from "@/app/(workspace)/trusts/[trustId]/approvals/[requestId]/page";
import { Approvals } from "@/components/trusts/approvals";
import StaffPage from "@/app/(workspace)/trusts/[trustId]/staff/page";
import RolesPage from "@/app/(workspace)/trusts/[trustId]/roles/page";
import AssignmentsPage from "@/app/(workspace)/trusts/[trustId]/assignments/page";
import { TrustProvider } from "@/components/trusts/trust-shell";
import * as authApi from "@/lib/api/auth";
import * as orgApi from "@/lib/api/organizations";
import { SessionProvider, useSession } from "@/lib/session";

import { mockApi } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const TRUST: orgApi.Organization = {
  id: 1,
  organization_type: "TRUST",
  onboarding_status: "COMPLETE",
  legal_name: "VEENAKSHARA QA Education Trust",
  display_name: "VEENAKSHARA QA Education Trust",
  timezone: "Asia/Kolkata",
  contact_email: null,
  contact_phone: null,
  contact_address: null,
  status: "ACTIVE",
  created_at: "2026-12-11T10:48:00Z",
  updated_at: "2026-12-11T10:48:00Z",
  row_version: 1,
};

function setupPrincipal(canRead = true) {
  navigation.pathname = "/trusts/1";
  const me: authApi.Me = {
    user: {
      id: 5,
      username: "qa.principal",
      first_name: "QA",
      last_name: "Principal",
      login_email: "qa.principal@veenakshara-qa.example",
      email_verified: true,
      mobile_number: null,
      mobile_verified: false,
      account_status: "ACTIVE",
    },
    session: {
      id: 101,
      issued_at: "2026-12-12T08:00:00Z",
      status: "ACTIVE",
      last_activity_at: "2026-12-12T08:00:00Z",
      expires_at: "2026-12-13T08:00:00Z",
      idle_expires_at: null,
      reauthenticated_at: "2026-12-12T08:00:00Z",
      reauth_expires_at: null,
      reauth_fresh: true,
      redirect_to: null,
      auth_method: "PASSWORD",
    },
    is_platform_operator: false,
    platform_activation_pending: false,
    platform_roles: [],
    memberships: [
      {
        organization_id: 1,
        legal_name: TRUST.legal_name,
        display_name: TRUST.display_name,
        organization_status: "ACTIVE",
        organization_type: "TRUST",
        membership_id: 2,
        membership_status: "ACTIVE",
        tenant_permissions: [],
        school_permissions: {
          "1": [
            "audit.view",
            "campus.view",
            ...(canRead ? ["membership.view", "role.view"] : []),
            "membership.invite_school",
            "organization.view",
            "role.assign",
            "school.manage",
            "school.view",
          ],
        },
      },
    ],
  };
  vi.spyOn(authApi, "getMe").mockResolvedValue({ ok: true, data: me });
}

const at = "2026-12-11T10:48:00Z";
const role: orgApi.Role = {
  id: 8, organization_id: 1, role_code: "STAFF_VIEW", display_name: "Staff viewer",
  is_system_role: false, status: "ACTIVE", template_code: null,
  permissions: ["school.view"], created_at: at, updated_at: at, row_version: 1,
};
const member: orgApi.Member = {
  organization_id: 1, membership_id: 3, user_id: 6, login_email: "member@example.test",
  membership_status: "ACTIVE", account_status: "ACTIVE", joined_at: at, revoked_at: null,
  created_at: at, updated_at: at, row_version: 1,
};
const protectedRole: orgApi.Role = { ...role, id: 9, display_name: "Protected role", is_system_role: true };
const permission: orgApi.Permission = {
  id: 1, code: "school.view", resource: "school", action: "view", description: "View schools", school_applicable: true,
  module_code: "SCHOOL_FOUNDATION", scope_applicability: "SCHOOL_APPLICABLE", protected_governance: false,
  access_administration: false, sensitive_data: false, governed_approval: false,
  general_delegation: "ELIGIBLE", acting_authority_eligible: true, approval_delegation: "NOT_APPLICABLE",
};

function schoolChoices() {
  vi.spyOn(orgApi, "listRoles").mockResolvedValue({ ok: true, data: [role, protectedRole] });
  vi.spyOn(orgApi, "listPermissions").mockResolvedValue({ ok: true, data: [permission] });
  vi.spyOn(orgApi, "listMembers").mockResolvedValue({
    ok: true, data: [member, { ...member, membership_id: 2, login_email: "principal@example.test" }],
  });
}

function SessionReady() {
  return useSession().status.state === "ready" ? <span>Session ready</span> : null;
}

function wrap(ui: React.ReactNode) {
  return (
    <SessionProvider>
      <TrustProvider value={{ trust: TRUST, reload: async () => {},
        selectedSchool: { id: 1, name: "VEENAKSHARA QA School", reload: async () => {} } }}><SessionReady />{ui}</TrustProvider>
    </SessionProvider>
  );
}

describe("SCHOOL-FOUNDATION-002 Frontend", () => {
  it("renders SchoolProfile and submits permitted PATCH fields without school_code or status", async () => {
    mockApi();
    setupPrincipal();
    const school: orgApi.School = {
      id: 1,
      organization_id: 1,
      school_code: "QA-SCHOOL-01",
      legal_name: "VEENAKSHARA QA School",
      display_name: "VEENAKSHARA QA School",
      contact_email: "qa@school.example",
      contact_phone: "+919999999999",
      contact_address: "Campus Road",
      status: "ACTIVE",
      created_at: "2026-12-11T10:48:00Z",
      updated_at: "2026-12-11T10:48:00Z",
      row_version: 3,
    };
    navigation.params = { schoolId: "1" };
    navigation.pathname = "/trusts/1/schools/1";
    const updated = { ...school, display_name: "Updated School", row_version: 4 };
    vi.spyOn(orgApi, "getSchool")
      .mockResolvedValueOnce({ ok: true, data: school })
      .mockResolvedValue({ ok: true, data: updated });
    const updateSpy = vi
      .spyOn(orgApi, "updateSchool")
      .mockResolvedValue({ ok: true, data: { ...school, display_name: "Updated School", row_version: 4 } });

    render(wrap(<SchoolProfilePage />));
    expect(await screen.findByText("QA-SCHOOL-01")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Edit profile" }));
    const displayInput = screen.getByLabelText("Display name") as HTMLInputElement;
    fireEvent.change(displayInput, { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Enter a display name and legal name.")).toBeTruthy();
    expect(updateSpy).not.toHaveBeenCalled();
    updateSpy.mockResolvedValueOnce({ ok: false, kind: "conflict", message: "The record changed." });
    fireEvent.change(displayInput, { target: { value: "Updated School" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("The record changed.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Load the latest version" }));
    expect(await screen.findByRole("heading", { name: "Updated School" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Edit profile" }));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("School profile updated.")).toBeTruthy();
    expect(updateSpy).toHaveBeenLastCalledWith(1, 1, 4, {
      legal_name: "VEENAKSHARA QA School",
      display_name: "Updated School",
      contact_email: "qa@school.example",
      contact_phone: "+919999999999",
      contact_address: "Campus Road",
    });
  });

  it("renders read-only SchoolCampuses without create/assign controls", async () => {
    mockApi();
    setupPrincipal();
    const campus: orgApi.Campus = {
      id: 10,
      organization_id: 1,
      campus_code: "MAIN",
      name: "Main Campus",
      address_json: { city: "Bengaluru" },
      status: "ACTIVE",
      created_at: "2026-12-11T10:48:00Z",
      updated_at: "2026-12-11T10:48:00Z",
      row_version: 1,
    };
    vi.spyOn(orgApi, "listSchoolCampuses").mockResolvedValue({
      ok: true,
      data: { items: [campus], total: 1, limit: 25, offset: 0 },
    });
    vi.spyOn(orgApi, "getSchoolCampus").mockResolvedValue({ ok: true, data: campus });

    render(wrap(<SchoolCampuses schoolId={1} />));
    expect(await screen.findByText("Main Campus")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /add|create|assign/i })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "View details" }));
    expect(await screen.findByText("Campus Details — Main Campus")).toBeTruthy();
  });

  it("renders Approvals with 6 status tabs, 6-column table, and school_id filter", async () => {
    mockApi();
    setupPrincipal();
    vi.spyOn(orgApi, "listApprovalTypes").mockResolvedValue({
      ok: true,
      data: { items: [], total: 0 },
    });
    const pageSpy = vi.spyOn(orgApi, "pageApprovals").mockResolvedValue({
      ok: true,
      data: {
        items: [
          {
            id: 42,
            organization_id: 1,
            scope_type: "SCHOOL",
            school_id: 1,
            request_type: "FEE_CONCESSION",
            target_kind: "STUDENT",
            target_id: 7,
            requested_action: "APPROVE",
            payload_json: null,
            reason: "Sibling concession",
            required_permission: "school.manage",
            requested_by_user_id: 5,
            status: "PENDING",
            expires_at: null,
            decided_at: null,
            decided_by_user_id: null,
            decision_remarks: null,
            executed_at: null,
            executed_by_user_id: null,
            correlation_id: "c-1",
            created_at: "2026-12-12T08:00:00Z",
            updated_at: "2026-12-12T08:00:00Z",
            row_version: 1,
          },
        ],
        total: 1,
        limit: 25,
        offset: 0,
      },
    });

    render(wrap(<Approvals />));
    for (const tab of ["All Requests", "Pending", "Approved", "Rejected", "Cancelled", "Expired"]) {
      expect(screen.getByRole("tab", { name: tab })).toBeTruthy();
    }
    expect(await screen.findByText("#42")).toBeTruthy();
    expect(screen.getByText("User #5")).toBeTruthy();
    expect(screen.getByRole("link", { name: "View details" })).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "Pending" }));
    await waitFor(() =>
      expect(pageSpy).toHaveBeenCalledWith(1, { status: "PENDING", schoolId: 1, limit: 25, offset: 0 }),
    );
  });

  it("loads school-scoped Staff, Roles, and Assignments with schoolId without Trust-only controls", async () => {
    mockApi();
    setupPrincipal();
    const membersSpy = vi.spyOn(orgApi, "listMembers").mockResolvedValue({ ok: true, data: [] });
    const invsSpy = vi.spyOn(orgApi, "listMemberInvitations").mockResolvedValue({ ok: true, data: [] });
    const rolesSpy = vi.spyOn(orgApi, "listRoles").mockResolvedValue({ ok: true, data: [] });
    const permsSpy = vi.spyOn(orgApi, "listPermissions").mockResolvedValue({ ok: true, data: [] });
    const assignSpy = vi.spyOn(orgApi, "listRoleAssignments").mockResolvedValue({ ok: true, data: [] });

    render(wrap(<StaffPage />));
    await waitFor(() => expect(membersSpy).toHaveBeenCalledWith(1, 1));
    await waitFor(() => expect(invsSpy).toHaveBeenCalledWith(1, 1));

    render(wrap(<RolesPage />));
    await waitFor(() => expect(rolesSpy).toHaveBeenCalledWith(1, 1));
    await waitFor(() => expect(permsSpy).toHaveBeenCalledWith(1, 1));
    expect(screen.queryByRole("link", { name: "New role" })).toBeNull();

    render(wrap(<AssignmentsPage />));
    await waitFor(() => expect(assignSpy).toHaveBeenCalledWith(1, { schoolId: 1 }));
  });

  it("creates a scoped invitation using selected eligible roles and reloads the list", async () => {
    mockApi();
    setupPrincipal();
    schoolChoices();
    const invitation: orgApi.Invitation = {
      id: 11, organization_id: 1, invited_email: "invited@example.test", role_id: role.id,
      scope_type: "SCHOOL", status: "PENDING", expires_at: "2099-01-01T00:00:00Z",
      accepted_at: null, revoked_at: null, created_at: at,
    };
    const list = vi.spyOn(orgApi, "listMemberInvitations").mockResolvedValueOnce({ ok: true, data: [] })
      .mockResolvedValue({ ok: true, data: [invitation] });
    const invite = vi.spyOn(orgApi, "inviteMember").mockResolvedValue({ ok: true, data: invitation });
    render(wrap(<StaffPage />));
    expect(await screen.findByText(/Invite eligible staff to this school/)).toBeTruthy();
    await waitFor(() => expect((screen.getByRole("button", { name: "Invite staff member" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Invite staff member" }));
    expect(screen.queryByRole("option", { name: "Protected role" })).toBeNull();
    fireEvent.change(screen.getByRole("textbox", { name: /email/i }), { target: { value: invitation.invited_email! } });
    fireEvent.change(screen.getByRole("combobox", { name: "Role" }), { target: { value: String(role.id) } });
    fireEvent.click(screen.getByRole("button", { name: /create invitation|send invitation|record invitation/i }));
    await waitFor(() => expect(invite).toHaveBeenCalledWith(1, expect.objectContaining({
      school_id: 1, scope_type: "SCHOOL", role_id: role.id, invited_email: invitation.invited_email,
    })));
    expect(await screen.findByText(invitation.invited_email!)).toBeTruthy();
    expect(list).toHaveBeenCalledTimes(2);
  });

  it("assigns and withdraws an eligible role through the real school route", async () => {
    mockApi();
    setupPrincipal();
    schoolChoices();
    const assignment: orgApi.RoleAssignment = {
      id: 12, organization_id: 1, membership_id: member.membership_id, role_id: role.id,
      school_id: 1, scope_type: "SCHOOL", starts_at: at, ends_at: null,
      status: "ACTIVE", created_at: at, updated_at: at, row_version: 5,
    };
    const list = vi.spyOn(orgApi, "listRoleAssignments").mockResolvedValueOnce({ ok: true, data: [] })
      .mockResolvedValueOnce({ ok: true, data: [assignment] }).mockResolvedValue({ ok: true, data: [] });
    const assign = vi.spyOn(orgApi, "assignRole").mockResolvedValue({ ok: true, data: assignment });
    const revoke = vi.spyOn(orgApi, "revokeRoleAssignment")
      .mockResolvedValue({ ok: true, data: { ...assignment, status: "REVOKED" } });
    render(wrap(<AssignmentsPage />));
    await waitFor(() => expect((screen.getByRole("button", { name: "Assign role" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Assign role" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.queryByRole("option", { name: "principal@example.test" })).toBeNull();
    expect(dialog.queryByRole("option", { name: "Protected role" })).toBeNull();
    fireEvent.change(dialog.getByRole("combobox", { name: "Staff member" }), { target: { value: String(member.membership_id) } });
    fireEvent.change(dialog.getByRole("combobox", { name: "Role" }), { target: { value: String(role.id) } });
    fireEvent.click(dialog.getByRole("button", { name: "Assign role" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith(1, {
      scope_type: "SCHOOL", school_id: 1, membership_id: member.membership_id, role_id: role.id, ends_at: null,
    }));
    expect(await screen.findByText("VEENAKSHARA QA School")).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: /^Withdraw Staff viewer/ }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Withdraw role" }));
    await waitFor(() => expect(revoke).toHaveBeenCalledExactlyOnceWith(1, assignment.id, assignment.row_version));
    await waitFor(() => expect(list).toHaveBeenCalledTimes(3));
  });

  it("requests approval detail only for the selected school", async () => {
    mockApi();
    setupPrincipal();
    navigation.params = { requestId: "42" };
    navigation.pathname = "/trusts/1/approvals/42";
    const getApproval = vi.spyOn(orgApi, "getApproval").mockResolvedValue({
      ok: false, kind: "not_found", message: "Approval request not found.",
    });
    render(wrap(<ApprovalDetailPage />));
    expect(await screen.findByText("Approval request not found.")).toBeTruthy();
    expect(getApproval).toHaveBeenCalledExactlyOnceWith(1, 42, 1);
  });

  it("shows a capacity approval request as a plain summary, not raw data", async () => {
    mockApi();
    setupPrincipal();
    navigation.params = { requestId: "42" };
    navigation.pathname = "/trusts/1/approvals/42";
    vi.spyOn(orgApi, "getApproval").mockResolvedValue({
      ok: true,
      data: {
        history: [],
        request: {
          id: 42, organization_id: 1, scope_type: "SCHOOL", school_id: 1, request_type: "CAP_RULE", target_kind: "CAPACITY_PLAN",
          target_id: 7, requested_action: "APPROVE", reason: "Approve capacity plan #7 (rev 2)", required_permission: "academic_capacity.approve",
          requested_by_user_id: 99, status: "PENDING", expires_at: null, decided_at: null, decided_by_user_id: null, decision_remarks: null,
          executed_at: null, executed_by_user_id: null, correlation_id: "c", created_at: "2026-12-20T05:00:00Z", updated_at: "2026-12-20T05:00:00Z", row_version: 1,
          payload_json: {
            academic_year_id: 4, scope_level: "SECTION", planned_capacity: 48, revision_number: 2, school_name: "VEENAKSHARA QA School",
            academic_year_name: "Year 2026-27", configuration_name: "CBSE 2026", class_name: "Class 6", stream_name: null, section_name: "Section A",
            campus_name: "Alpha Main", effective_from: "2026-04-01", effective_to: null, previous_approved_capacity: 42, previous_revision_number: 1,
          },
        },
      },
    });
    render(wrap(<ApprovalDetailPage />));
    expect(await screen.findByRole("heading", { name: "Capacity plan" })).toBeTruthy();
    expect(screen.getByText("Section: Class 6 · Section A")).toBeTruthy();
    expect(screen.getByText("48")).toBeTruthy();
    expect(screen.getByText("42 seats")).toBeTruthy();
    expect(screen.getByText("Alpha Main")).toBeTruthy();
    expect(screen.queryByText(/planned_capacity/)).toBeNull();
  });

  it("denies all three routes without school read permissions before loading their data", async () => {
    mockApi();
    setupPrincipal(false);
    const members = vi.spyOn(orgApi, "listMembers");
    const roles = vi.spyOn(orgApi, "listRoles");
    const assignments = vi.spyOn(orgApi, "listRoleAssignments");
    render(wrap(<><StaffPage /><RolesPage /><AssignmentsPage /></>));
    await screen.findByText("Session ready");
    expect(screen.getAllByText("Not available to your account")).toHaveLength(3);
    expect(members).not.toHaveBeenCalled();
    expect(roles).not.toHaveBeenCalled();
    expect(assignments).not.toHaveBeenCalled();
  });
});
