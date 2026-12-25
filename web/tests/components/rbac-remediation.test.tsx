/** RBAC-FE-REMEDIATION-001: dates at the institution, server-decided actions and honest failures. */

import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AccessHistory } from "@/components/access/access-history";
import { PersonalOverrides } from "@/components/access/overrides";
import { DelegatedAuthority } from "@/components/delegations/delegated-authority";
import { RoleDetail } from "@/components/trusts/roles";
import { institutionDayEnd, institutionDayStart } from "@/lib/institution-time";
import { isPast } from "@/lib/format";

import { mockApi, renderInTrust } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const originalZone = process.env.TZ;
afterEach(() => {
  process.env.TZ = originalZone;
});

describe("Institution day boundaries", () => {
  it.each(["Asia/Kolkata", "America/New_York"])("are the same instants from a browser in %s", (browser) => {
    process.env.TZ = browser;
    expect(institutionDayStart("2026-04-01")).toBe("2026-03-31T18:30:00.000Z");
    expect(institutionDayEnd("2026-04-01")).toBe("2026-04-01T18:29:59.000Z");
    expect(institutionDayStart("2027-01-01", "Asia/Kolkata")).toBe("2026-12-31T18:30:00.000Z");
  });

  it("follow a configured zone across its clock changes", () => {
    // New York springs forward on 8 March 2026: that day is an hour shorter.
    expect(institutionDayStart("2026-03-08", "America/New_York")).toBe("2026-03-08T05:00:00.000Z");
    expect(institutionDayEnd("2026-03-08", "America/New_York")).toBe("2026-03-09T03:59:59.000Z");
    expect(institutionDayStart("2026-11-01", "America/New_York")).toBe("2026-11-01T04:00:00.000Z");
    expect(institutionDayEnd("2026-11-01", "America/New_York")).toBe("2026-11-02T04:59:59.000Z");
  });

  it("activate at the start and expire after the end, not before", () => {
    const starts = Date.parse(institutionDayStart("2026-04-01"));
    const ends = institutionDayEnd("2026-04-01");
    expect(starts).toBe(Date.parse("2026-03-31T18:30:00Z"));
    const now = vi.spyOn(Date, "now");
    now.mockReturnValue(Date.parse("2026-04-01T18:29:58Z"));
    expect(isPast(ends)).toBe(false);
    now.mockReturnValue(Date.parse("2026-04-01T18:30:00Z"));
    expect(isPast(ends)).toBe(true);
    now.mockRestore();
  });

  it("sends a personal addition's days in the institution's zone", async () => {
    process.env.TZ = "America/New_York";
    const api = mockApi();
    api.reply("GET /organizations/9001/members/2/permission-overrides", 200, { items: [], total: 0 });
    renderInTrust(
      <PersonalOverrides organizationId={9001} membershipId={2} personName="Clerk" schools={new Map()} onChanged={() => {}} />,
    );
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /Add permission/ }));
    const dialog = within(screen.getByRole("dialog"));
    await user.selectOptions(await dialog.findByLabelText("Permission"), "membership.view");
    await user.type(dialog.getByLabelText(/^First day/), "2027-03-01");
    await user.type(dialog.getByLabelText(/^Last day/), "2027-03-02");
    await user.type(dialog.getByLabelText(/Reason/), "Cover");
    await user.click(dialog.getByRole("button", { name: "Grant permission" }));
    await vi.waitFor(() => expect(api.writes()).toHaveLength(1));
    expect(api.writes()[0].body).toMatchObject({
      starts_at: "2027-02-28T18:30:00.000Z",
      ends_at: "2027-03-02T18:29:59.000Z",
    });
  });
});

const delegation = (id: number, can_revoke: boolean | undefined) => ({
  id,
  organization_id: 9001,
  delegation_kind: "GENERAL_PERMISSION",
  grantor_membership_id: 3,
  recipient_membership_id: 2,
  permission_code: "membership.view",
  scope_type: "TENANT",
  school_id: null,
  resource_id: null,
  acting_for_membership_id: null,
  is_continuing: true,
  starts_at: "2026-04-01T00:00:00Z",
  ends_at: null,
  reason: `Reason ${id}`,
  status: "ACTIVE",
  effective_state: "ACTIVE",
  ineffective_reason: null,
  revocation_reason: null,
  row_version: 3,
  can_revoke,
});

describe("Server-decided actions and honest failures", () => {
  it("offers Revoke only where the server says this person may, and not when it does not say", async () => {
    const api = mockApi();
    api.reply("GET /organizations/9001/delegations", 200, {
      items: [delegation(1, true), delegation(2, false), delegation(3, undefined)],
      total: 3,
    });
    renderInTrust(<DelegatedAuthority organizationId={9001} kind="GENERAL" />);
    await screen.findByRole("table", { name: "Delegated permissions" });
    expect(screen.getAllByRole("button", { name: /^Revoke / })).toHaveLength(1);
  });

  it("locks permission changes when the role's holders cannot be read", async () => {
    const api = mockApi();
    api.fail("GET /organizations/9001/role-assignments", 500);
    const role = api.data.roles.find((r: { is_system_role: boolean }) => !r.is_system_role)!;
    navigation.pathname = `/trusts/9001/roles/${role.id}`;
    navigation.params = { trustId: "9001", roleId: String(role.id) };
    renderInTrust(<RoleDetail />);
    expect(await screen.findByText(/Permission and status changes are unavailable/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Deactivate role|Reactivate role/ })).toBeNull();
    for (const box of screen.getAllByRole("checkbox")) expect((box as HTMLInputElement).disabled).toBe(true);
  });

  it("asks the server for history by actor and institution dates, and refuses a backwards period", async () => {
    const api = mockApi();
    renderInTrust(<AccessHistory />);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText(/From date/), "2026-04-01");
    await user.type(screen.getByLabelText(/To date/), "2026-04-02");
    await vi.waitFor(() =>
      expect(api.calls.some((c) => c.path.includes("from_date=2026-04-01&to_date=2026-04-02"))).toBe(true),
    );
    await user.clear(screen.getByLabelText(/To date/));
    await user.type(screen.getByLabelText(/To date/), "2026-03-01");
    expect(await screen.findByText(/neither date is applied/)).toBeTruthy();
    expect(api.calls.some((c) => c.path.includes("to_date=2026-03-01"))).toBe(false);
  });
});
