// SCH-014: approval delegation, and the single-step approval of a capacity plan.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApprovalDelegations } from "@/components/delegations/approval-delegations";
import { ApprovalDetail } from "@/components/trusts/approval-detail";
import { TrustProvider } from "@/components/trusts/trust-shell";
import * as planning from "@/lib/api/academic-planning";
import type { ApiFailure } from "@/lib/api/client";
import * as organizations from "@/lib/api/organizations";
import type { ApprovalRequest, Member, Organization } from "@/lib/api/organizations";
import * as policies from "@/lib/api/policies";
import type { ApprovalPolicyRule } from "@/lib/api/policies";
import * as rbac from "@/lib/api/rbac";
import type { Delegation } from "@/lib/api/rbac";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const ok = <T,>(data: T) => ({ ok: true as const, data });
const refused = (kind: ApiFailure["kind"], message: string, code?: string) => ({
  ok: false as const,
  kind,
  message,
  code,
});

const rule: ApprovalPolicyRule = {
  id: 5, organization_id: 1, scope_type: "SCHOOL", school_id: 1, rule_code: "SEATS", target_kind: "CAPACITY_PLAN",
  action_code: "APPROVE", create_permission: "academic.manage", approve_permission: "academic_capacity.approve",
  required_steps: 1, allow_delegation: true, threshold_json: null, validity_hours: 72, effective_from: "2026-04-01",
  effective_to: null, status: "ACTIVE", change_reason: "r", is_mandatory: false, row_version: 2,
};

const member = (membership_id: number, user_id: number, first_name: string): Member => ({
  membership_id, organization_id: 1, user_id, login_email: null, membership_status: "ACTIVE", account_status: "ACTIVE",
  joined_at: null, revoked_at: null, created_at: "2026-04-01T00:00:00Z", updated_at: "2026-04-01T00:00:00Z",
  row_version: 1, first_name, last_name: "Sharma",
});

const delegation = (over: Partial<Delegation>): Delegation => ({
  id: 1, organization_id: 1, delegation_kind: "APPROVAL_AUTHORITY", grantor_membership_id: 1, recipient_membership_id: 2,
  permission_code: "academic_capacity.approve", scope_type: "SCHOOL", school_id: 1, resource_id: null,
  acting_for_membership_id: null, approval_policy_rule_id: 5, approval_target_kind: "CAPACITY_PLAN",
  approval_action_code: "APPROVE", is_continuing: false, source_assignment_id: 1, starts_at: "2026-12-01T00:00:00Z",
  ends_at: "2027-01-01T00:00:00Z", reason: "Leave cover", status: "ACTIVE", effective_state: "ACTIVE",
  ineffective_reason: null, granted_by_user_id: 501, revoked_at: null, revoked_by_user_id: null,
  revocation_reason: null, row_version: 1, created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z",
  // As the server answers it: only an active row can be revoked.
  can_revoke: (over.status ?? "ACTIVE") === "ACTIVE",
  ...over,
});

const request = (over: Partial<ApprovalRequest> = {}): ApprovalRequest => ({
  id: 42, organization_id: 1, scope_type: "SCHOOL", school_id: 1, request_type: "SEATS", target_kind: "CAPACITY_PLAN",
  target_id: 7, requested_action: "APPROVE", payload_json: null, reason: "Approve capacity plan",
  required_permission: "academic_capacity.approve", requested_by_user_id: 99, status: "PENDING", expires_at: null,
  decided_at: null, decided_by_user_id: null, decision_remarks: null, executed_at: null, executed_by_user_id: null,
  correlation_id: "c", created_at: "2026-12-20T05:00:00Z", updated_at: "2026-12-20T05:00:00Z", row_version: 1,
  may_decide: true,
  capacity_plan: { id: 7, status: "PENDING_APPROVAL", row_version: 3, may_approve: false, may_reject: true },
  ...over,
});
const approved = (may_approve: boolean, may_reject = true, over: Partial<ApprovalRequest> = {}) =>
  request({
    status: "APPROVED", may_decide: false,
    capacity_plan: { id: 7, status: "PENDING_APPROVAL", row_version: 3, may_approve, may_reject },
    ...over,
  });

function mount(node: React.ReactNode) {
  const data = createData();
  const trust = data.organizations[0] as Organization;
  navigation.params = { trustId: String(trust.id), requestId: "42" };
  navigation.pathname = `/trusts/${trust.id}/approvals/42`;
  return render(
    <SessionContext.Provider
      value={{
        status: { state: "ready", me: meFor(data) },
        retry: () => {},
        signOut: async () => ok({ status: "signed_out" }),
      }}
    >
      <TrustProvider value={{ trust, reload: async () => {} }}>{node}</TrustProvider>
    </SessionContext.Provider>,
  );
}

beforeEach(() => vi.restoreAllMocks());

describe("SCH-014 approval delegation", () => {
  const screenProps = {
    orgId: 1, schoolId: 1, currentUserId: 501, canAssign: true, canListMembers: true, holds: () => true,
  };
  function stub(items: Delegation[], rules: ApprovalPolicyRule[] = [rule]) {
    vi.spyOn(rbac, "listApprovalDelegations").mockResolvedValue(ok({ items, total: items.length }));
    vi.spyOn(policies, "listApprovalPolicyRules").mockResolvedValue(ok({ items: rules }));
    vi.spyOn(organizations, "listMembers").mockResolvedValue(
      ok([member(1, 501, "Meera"), member(2, 502, "Arjun")]),
    );
  }

  it("shows names, every state with its reason, and Trust-wide delegations as read-only", async () => {
    stub([
      delegation({ id: 1, effective_state: "SCHEDULED" }),
      delegation({ id: 2, effective_state: "INEFFECTIVE", ineffective_reason: "RECIPIENT_INACTIVE" }),
      delegation({ id: 3, effective_state: "EXPIRED" }),
      delegation({ id: 4, status: "REVOKED", effective_state: "REVOKED", revocation_reason: "Back early" }),
      delegation({ id: 5, effective_state: "UNVERIFIED_TIME" }),
      delegation({ id: 6, scope_type: "TENANT", school_id: null }),
    ]);
    mount(<ApprovalDelegations {...screenProps} />);
    const table = await screen.findByRole("table", { name: "Approval delegations" });
    for (const text of ["Scheduled", "Not in effect", "Expired", "Revoked", "Cannot be verified", "Active"]) {
      expect(within(table).getAllByText(text).length).toBeGreaterThan(0);
    }
    expect(within(table).getByText("The colleague’s account is not active.")).toBeTruthy();
    expect(within(table).getByText(/cannot confirm the time/)).toBeTruthy();
    expect(within(table).getByText("Reason: Back early")).toBeTruthy();
    expect(within(table).getByText("Trust-wide (read-only)")).toBeTruthy();
    expect(within(table).getAllByText("Arjun Sharma").length).toBe(6);
    // Scheduled, ineffective and unverifiable ones can still be revoked; expired and revoked cannot.
    expect(within(table).getAllByRole("button", { name: "Revoke delegation to Arjun Sharma" })).toHaveLength(3);
  });

  it("requires an end date and grants a dated, School-scoped delegation to a named colleague", async () => {
    const user = userEvent.setup();
    stub([]);
    const grant = vi.spyOn(rbac, "grantApprovalDelegation").mockResolvedValue(
      ok({ ...delegation({}), advisory_sod_warnings: [] }),
    );
    mount(<ApprovalDelegations {...screenProps} />);
    await user.click(await screen.findByRole("button", { name: "Delegate approval" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.queryByRole("option", { name: "Meera Sharma" })).toBeNull();
    await user.selectOptions(dialog.getByLabelText("Colleague"), "2");
    await user.type(dialog.getByLabelText("Reason"), "Leave cover");
    await user.click(dialog.getByRole("button", { name: "Delegate" }));
    expect(dialog.getByText("Choose the end date. A delegation always ends.")).toBeTruthy();
    expect(grant).not.toHaveBeenCalled();
    await user.type(dialog.getByLabelText("End date"), "2099-01-31");
    await user.click(dialog.getByRole("button", { name: "Delegate" }));
    await waitFor(() => expect(grant).toHaveBeenCalledTimes(1));
    expect(grant.mock.calls[0][1]).toEqual({
      approval_policy_rule_id: 5, recipient_membership_id: 2, permission_code: "academic_capacity.approve",
      scope_type: "SCHOOL", school_id: 1, reason: "Leave cover", starts_at: null,
      ends_at: "2099-01-31T18:29:59.000Z", is_continuing: false,
    });
    expect(await screen.findByText("Approval duty delegated to Arjun Sharma.")).toBeTruthy();
  });

  it("revokes at the version seen, with a reason", async () => {
    const user = userEvent.setup();
    stub([delegation({ row_version: 4 })]);
    const revoke = vi.spyOn(rbac, "revokeApprovalDelegation").mockResolvedValue(ok(delegation({})));
    mount(<ApprovalDelegations {...screenProps} />);
    await user.click(await screen.findByRole("button", { name: "Revoke delegation to Arjun Sharma" }));
    const dialog = within(screen.getByRole("dialog"));
    await user.type(dialog.getByLabelText("Reason"), "Returned");
    await user.click(dialog.getByRole("button", { name: "Revoke delegation" }));
    await waitFor(() => expect(revoke).toHaveBeenCalledWith(1, 1, { expected_row_version: 4, reason: "Returned" }));
  });

  it("offers no grant for a rule that cannot be delegated from a School", async () => {
    stub([], [
      { ...rule, id: 6, scope_type: "TENANT", school_id: null, is_mandatory: true },
      { ...rule, id: 7, allow_delegation: false },
      { ...rule, id: 8, target_kind: "OTHER" },
    ]);
    mount(<ApprovalDelegations {...screenProps} />);
    expect(await screen.findByText(/No rule in force here can be delegated by you/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Delegate approval" })).toBeNull();
  });
});

describe("SCH-014 single-step capacity approval", () => {
  const read = (...states: ApprovalRequest[]) => {
    const spy = vi.spyOn(organizations, "getApproval");
    states.forEach((state) => spy.mockResolvedValueOnce(ok({ request: state, history: [] })));
    spy.mockResolvedValue(ok({ request: states[states.length - 1], history: [] }));
    return spy;
  };
  async function confirm(user: ReturnType<typeof userEvent.setup>, open: string, submit: string) {
    await user.click(await screen.findByRole("button", { name: open }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: submit }));
  }

  it("approves the request and then completes the plan at the version just read", async () => {
    const user = userEvent.setup();
    read(request(), approved(true), request({ status: "APPROVED", may_decide: false, capacity_plan: { id: 7, status: "APPROVED", row_version: 4, may_approve: false, may_reject: false } }));
    const decide = vi.spyOn(organizations, "decideApproval").mockResolvedValue(ok(approved(false)));
    const finish = vi.spyOn(planning, "approveCapacityPlan").mockResolvedValue(ok({} as planning.CapacityPlan));
    mount(<ApprovalDetail />);
    await confirm(user, "Approve", "Approve");
    expect(await screen.findByText("Approved. The capacity plan is now in effect.")).toBeTruthy();
    expect(decide).toHaveBeenCalledTimes(1);
    expect(finish).toHaveBeenCalledWith(9001, 1, 7, 3);
  });

  it("shows an interrupted completion and offers Complete while the server allows it", async () => {
    const user = userEvent.setup();
    read(request(), approved(true));
    vi.spyOn(organizations, "decideApproval").mockResolvedValue(ok(approved(false)));
    const finish = vi.spyOn(planning, "approveCapacityPlan")
      .mockResolvedValueOnce(refused("network", "The server could not be reached."))
      .mockResolvedValue(ok({} as planning.CapacityPlan));
    mount(<ApprovalDetail />);
    await confirm(user, "Approve", "Approve");
    expect(await screen.findByText("The server could not be reached.")).toBeTruthy();
    expect(await screen.findByText("Approved, not yet completed")).toBeTruthy();
    await confirm(user, "Complete", "Complete");
    await waitFor(() => expect(finish).toHaveBeenCalledTimes(2));
  });

  it("offers an approver only rejection once an approval can no longer be completed", async () => {
    const user = userEvent.setup();
    read(approved(false, true, { expires_at: "2026-01-01T00:00:00Z" }));
    const reject = vi.spyOn(planning, "rejectCapacityPlan").mockResolvedValue(ok({} as planning.CapacityPlan));
    mount(<ApprovalDetail />);
    expect(await screen.findByText(/expired before it was completed/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Complete" })).toBeNull();
    await confirm(user, "Reject and plan again", "Reject plan");
    await waitFor(() => expect(reject).toHaveBeenCalledWith(9001, 1, 7, 3, null));
  });

  it("gives the requester no decision, only withdrawal", async () => {
    read(request({ requested_by_user_id: 501 }));
    mount(<ApprovalDetail />);
    expect(await screen.findByRole("button", { name: "Cancel request" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
    expect(screen.queryByText(/academic_capacity\.approve/)).toBeNull();
    // Nothing decided yet: a message, not an empty table.
    expect(screen.getByText("No decisions recorded")).toBeTruthy();
    expect(screen.queryByRole("table", { name: "Decision history" })).toBeNull();
  });

  it("reloads after a conflict, keeps the message and follows the new answer", async () => {
    const user = userEvent.setup();
    const spy = read(request(), request({ may_decide: false }));
    const decide = vi.spyOn(organizations, "decideApproval").mockResolvedValue(
      refused("conflict", "Governing approval policy changed; delegated approval is no longer valid.", "CONFLICT"),
    );
    mount(<ApprovalDetail />);
    await confirm(user, "Approve", "Approve");
    expect(await screen.findByText(/delegated approval is no longer valid/)).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Approve" })).toBeNull());
    expect(spy).toHaveBeenCalledTimes(2);
    expect(decide).toHaveBeenCalledTimes(1);
  });

  it("keeps the wording of a coded refusal", async () => {
    const user = userEvent.setup();
    read(request());
    vi.spyOn(organizations, "decideApproval").mockResolvedValue(
      refused("forbidden", "You cannot approve or reject a request that you submitted.", "SELF_APPROVAL_FORBIDDEN"),
    );
    mount(<ApprovalDetail />);
    await confirm(user, "Approve", "Approve");
    expect(await screen.findByText(/a request that you submitted/)).toBeTruthy();
    expect(screen.queryByText("You do not have permission to decide this request.")).toBeNull();
  });
});
