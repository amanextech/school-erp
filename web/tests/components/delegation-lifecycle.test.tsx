import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AccessHistory } from "@/components/access/access-history";
import { SchoolDeparture } from "@/components/access/access-held";
import { DelegatedAuthority } from "@/components/delegations/delegated-authority";

import { mockApi, renderInTrust } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const AT = "2026-04-01T00:00:00Z";
const DELEGATIONS = "GET /organizations/9001/delegations";

const delegation = (id: number, effective_state: string, extra: Record<string, unknown> = {}) => ({
  id,
  organization_id: 9001,
  delegation_kind: "GENERAL_PERMISSION",
  grantor_membership_id: 1,
  recipient_membership_id: 2,
  permission_code: "membership.view",
  scope_type: "TENANT",
  school_id: null,
  resource_id: null,
  acting_for_membership_id: null,
  is_continuing: false,
  starts_at: AT,
  ends_at: "2026-12-31T18:29:59Z",
  reason: `Reason ${id}`,
  status: effective_state === "REVOKED" ? "REVOKED" : "ACTIVE",
  effective_state,
  ineffective_reason: null,
  revocation_reason: null,
  row_version: 3,
  can_revoke: effective_state === "ACTIVE",
  ...extra,
});

describe("Delegation lifecycle", () => {
  it("shows server states, filters them and reports what the person still holds after revoking", async () => {
    const api = mockApi();
    api.reply(DELEGATIONS, 200, {
      items: [delegation(1, "ACTIVE", { is_continuing: true, ends_at: null }), delegation(2, "EXPIRED")],
      total: 2,
    });
    api.reply("POST /organizations/9001/delegations/1/revoke", 200, delegation(1, "REVOKED"));
    api.reply("GET /organizations/9001/members/2/effective-access", 200, {
      allowed: true,
      role_sources: [{ assignment_id: 5 }],
      allow_overrides: [],
      delegations: [],
    });
    navigation.pathname = "/trusts/9001/delegations";
    renderInTrust(<DelegatedAuthority organizationId={9001} kind="GENERAL" />);
    const user = userEvent.setup();

    const table = await screen.findByRole("table", { name: "Delegated permissions" });
    expect(within(table).getByText("Continuing")).toBeTruthy();
    expect(within(table).getByText(/no fixed end date/)).toBeTruthy();
    expect(within(table).getAllByRole("button", { name: /^Revoke / })).toHaveLength(1);

    await user.selectOptions(screen.getByLabelText("State"), "EXPIRED");
    expect(screen.queryByText("Reason 1")).toBeNull();
    expect(screen.getAllByText("Reason 2").length).toBeGreaterThan(0);
    await user.selectOptions(screen.getByLabelText("State"), "");

    await user.click(screen.getAllByRole("button", { name: /^Revoke membership.view/ })[0]);
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Reason"), "No longer needed");
    await user.click(within(dialog).getByRole("button", { name: "Revoke delegation" }));

    expect(await screen.findByText(/currently holds .* through: 1 role\./)).toBeTruthy();
    expect(api.writes().at(-1)?.body).toEqual({ expected_row_version: 3, reason: "No longer needed" });
  });

  it("shows recorded history and asks the server for the chosen record type", async () => {
    const api = mockApi();
    api.reply("GET /organizations/9001/authorization-audit", 200, {
      items: [
        {
          id: 1,
          occurred_at: AT,
          actor_user_id: null,
          action_code: "permission_delegation.general_permission.revoked",
          outcome: "SUCCESS",
          school_id: null,
          subject_type: "permission_delegation",
          subject_id: 7,
          changes_json: { permission_code: "membership.view", reason: "Cover ended" },
        },
      ],
      total: 40,
    });
    navigation.pathname = "/trusts/9001/access-history";
    renderInTrust(<AccessHistory />);
    const user = userEvent.setup();

    const list = await screen.findByRole("list", { name: "Recorded changes" });
    expect(within(list).getByText("Delegation revoked")).toBeTruthy();
    expect(within(list).getByText("Cover ended")).toBeTruthy();
    expect(screen.getByText("1–1 of 40")).toBeTruthy();

    await user.selectOptions(screen.getByLabelText("Record type"), "role");
    await user.click(await screen.findByRole("button", { name: "Older" }));
    await screen.findByText("26–26 of 40");
    expect(api.calls.at(-1)?.path).toContain("subject_type=role&limit=25&offset=25");
  });

  it("shows what is recorded before removing someone from a School", async () => {
    const api = mockApi();
    api.reply("POST /organizations/9001/schools/1/members/2/remove", 200, { items: [] });
    const removed = vi.fn();
    navigation.pathname = "/trusts/9001/staff/2";
    renderInTrust(
      <SchoolDeparture
        organizationId={9001}
        membershipId={2}
        personName="t@example.test"
        schools={[{ id: 1, name: "Alpha" }]}
        roles={[]}
        onRemoved={removed}
      />,
    );
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Remove from Alpha" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("list", { name: "Access currently recorded" })).toBeTruthy();
    expect(within(dialog).getByText(/new role assignments there/)).toBeTruthy();
    expect(api.writes()).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "Remove from School" }));
    await vi.waitFor(() => expect(removed).toHaveBeenCalledWith("Alpha"));
  });
});
