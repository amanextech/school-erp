import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Approvals } from "@/components/trusts/approvals";
import { OnboardSchool } from "@/components/trusts/onboard-school";
import { Schools } from "@/components/trusts/schools";
import { SupportAccess } from "@/components/trusts/support";
import type { Organization } from "@/lib/api/organizations";
import { SessionProvider } from "@/lib/session";

import { mockApi, renderInTrust } from "../support/harness";
import { createData } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const standalone = {
  ...(createData().organizations[0] as Organization),
  organization_type: "STANDALONE_SCHOOL" as const,
};

async function fillOnboarding() {
  await userEvent.type(screen.getByLabelText("School code"), "V1");
  await userEvent.type(screen.getByLabelText("Legal name"), "Synthetic Vidya Trust School");
  await userEvent.type(screen.getByLabelText("Display name"), "Vidya");
  await userEvent.type(screen.getByLabelText("Contact email"), "office@example.test");
}

describe("Standalone school onboarding", () => {
  it("sends a mandatory Idempotency-Key and shows success only when the server says COMPLETE", async () => {
    const api = mockApi();
    api.data.persona = "owner";
    render(<SessionProvider><OnboardSchool /></SessionProvider>);
    await fillOnboarding();
    await userEvent.click(screen.getByRole("button", { name: "Onboard school" }));
    expect(await screen.findByText(/is set up and active/)).toBeTruthy();
    const sent = api.writes().find((c) => c.path === "/organizations/standalone-school")!;
    expect(sent.headers["Idempotency-Key"]).toMatch(/\S{8,}/);
    expect(screen.getByText("Next: appoint the first administrator")).toBeTruthy();
  });

  it("reuses the same key when an interrupted request is retried, and creates one school", async () => {
    const api = mockApi();
    api.data.persona = "owner";
    api.offline("POST /organizations/standalone-school");
    render(<SessionProvider><OnboardSchool /></SessionProvider>);
    await fillOnboarding();
    await userEvent.click(screen.getByRole("button", { name: "Onboard school" }));
    expect(await screen.findByRole("button", { name: "Try again" })).toBeTruthy();
    api.recover();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/is set up and active/)).toBeTruthy();
    const keys = api.writes().filter((c) => c.path === "/organizations/standalone-school").map((c) => c.headers["Idempotency-Key"]);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
    expect(api.data.onboardingCalls).toBe(1);
  });

  it("does not claim success while onboarding is still pending", async () => {
    const api = mockApi();
    api.data.persona = "owner";
    api.data.interruptOnboarding = true;
    render(<SessionProvider><OnboardSchool /></SessionProvider>);
    await fillOnboarding();
    await userEvent.click(screen.getByRole("button", { name: "Onboard school" }));
    expect(await screen.findByText(/has not finished/)).toBeTruthy();
    expect(screen.queryByText(/is set up and active/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/is set up and active/)).toBeTruthy();
    const keys = api.writes().filter((c) => c.path === "/organizations/standalone-school").map((c) => c.headers["Idempotency-Key"]);
    expect(new Set(keys).size).toBe(1);
  });

  it("is refused for someone who is not a platform owner", async () => {
    const api = mockApi();
    api.data.persona = "superadmin";
    render(<SessionProvider><OnboardSchool /></SessionProvider>);
    await fillOnboarding();
    await userEvent.click(screen.getByRole("button", { name: "Onboard school" }));
    expect((await screen.findAllByText(/Only a platform owner/)).length).toBeGreaterThan(0);
  });
});

describe("Schools", () => {
  it("lists a Trust's schools and can add one", async () => {
    const api = mockApi();
    renderInTrust(<Schools />);
    expect(await screen.findByRole("table", { name: "Schools" })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Add a school" }));
    const dialog = within(screen.getByRole("dialog"));
    await userEvent.type(dialog.getByLabelText("School code"), "S9");
    await userEvent.type(dialog.getByLabelText("Legal name"), "Synthetic Nine");
    await userEvent.type(dialog.getByLabelText("Display name"), "Nine");
    await userEvent.click(dialog.getByRole("button", { name: "Add school" }));
    await waitFor(() => expect(api.writes().some((c) => c.path.endsWith("/schools"))).toBe(true));
  });

  it("gives a standalone school no multi-school workflow", async () => {
    mockApi();
    renderInTrust(<Schools />, standalone);
    expect(await screen.findByText(/exactly one school/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add a school" })).toBeNull();
    expect(screen.queryByRole("table", { name: "Schools" })).toBeNull();
  });
});

describe("Support access", () => {
  it("authorizes with an Idempotency-Key, a bounded end time and only grantable actions", async () => {
    const api = mockApi();
    renderInTrust(<SupportAccess />);
    await userEvent.type(await screen.findByLabelText("Support person’s number"), "55");
    await userEvent.type(screen.getByLabelText("Why is access needed?"), "Fix a school code");
    await userEvent.click(screen.getByRole("checkbox", { name: "View schools" }));
    // Nothing that changes who has access is offered.
    expect(screen.queryByRole("checkbox", { name: /membership|member|give.*role/i })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Authorize support access" }));
    expect(await screen.findByText("Support access was authorized.")).toBeTruthy();
    const sent = api.writes().find((c) => c.path.endsWith("/support-grants"))!;
    expect(sent.headers["Idempotency-Key"]).toBeTruthy();
    expect(sent.body).toMatchObject({ operator_user_id: 55, actions: ["school.view"], scope_type: "TENANT" });
    const hours = (Date.parse(String(sent.body!.expires_at)) - Date.now()) / 3_600_000;
    expect(hours).toBeGreaterThan(0);
    expect(hours).toBeLessThanOrEqual(7 * 24);
    expect(sent.headers["X-Support-Grant-Id"]).toBeUndefined();
  });

  it("can withdraw an active grant", async () => {
    const api = mockApi();
    api.data.grants.push({
      id: 500, organization_id: 9001, scope_type: "TENANT", school_id: null, operator_id: 55,
      authorized_by_membership_id: 1, reason: "r", actions: ["school.view"], status: "ACTIVE",
      starts_at: "2026-12-01T09:00:00", expires_at: "2099-01-01T00:00:00", revoked_at: null,
      revoked_by_membership_id: null, renews_grant_id: null, correlation_id: "c", created_at: "2026-12-01T09:00:00", row_version: 1,
    });
    renderInTrust(<SupportAccess />);
    await userEvent.click(await screen.findByRole("button", { name: "Withdraw" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Withdraw access" }));
    await waitFor(() => expect(api.writes().some((c) => c.path.endsWith("/support-grants/500/revoke"))).toBe(true));
  });
});

describe("Approvals", () => {
  it("shows an honest empty state and offers no Create action when no types exist", async () => {
    mockApi();
    renderInTrust(<Approvals />);
    expect(await screen.findByText("No approval requests")).toBeTruthy();
    expect(await screen.findByText("No approval workflows are configured yet, so no approval requests can be submitted.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "New request" })).toBeNull();
  });

  it("lists server requests with a status filter", async () => {
    const api = mockApi();
    api.data.approvals.push({
      id: 1, organization_id: 9001, request_type: "SYNTHETIC_TYPE", target_kind: "SCHOOL", target_id: 1,
      requested_action: "DEACTIVATE", reason: "r", status: "PENDING", requested_by_user_id: 1,
      required_permission: "school.administer", scope_type: "TENANT", school_id: null,
      expires_at: null, decided_at: null, decision_remarks: null, executed_at: null,
      created_at: "2026-12-01T09:00:00", updated_at: "2026-12-01T09:00:00", row_version: 1, history: [],
    });
    renderInTrust(<Approvals />);
    expect(await screen.findByText("Synthetic type")).toBeTruthy();
    const filters = within(screen.getByRole("tablist", { name: "Approval status filter" }));
    expect(filters.getAllByRole("tab").map((tab) => tab.textContent)).toEqual([
      "All Requests", "Pending", "Approved", "Rejected", "Cancelled", "Expired",
    ]);
    expect(filters.getByRole("tab", { name: "All Requests", selected: true })).toBeTruthy();
    await userEvent.click(filters.getByRole("tab", { name: "Approved" }));
    expect(filters.getByRole("tab", { name: "Approved", selected: true })).toBeTruthy();
    expect(await screen.findByText("No requests with this status")).toBeTruthy();
    expect(screen.queryByText("Synthetic type")).toBeNull();
    expect(api.calls.some(({ method, path }) =>
      method === "GET" && path.split("?")[0] === "/organizations/9001/approvals" &&
      new URLSearchParams(path.split("?")[1]).get("status") === "APPROVED",
    )).toBe(true);
  });
});
