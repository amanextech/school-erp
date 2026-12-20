// SCH-033 School Setup Readiness & Onboarding Checklist.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { buildSchoolNav } from "@/components/dashboard/school-nav";
import { SchoolReadinessView } from "@/components/school-operations/school-readiness";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

let callCount = 0;

function stubApi() {
  callCount = 0;
  vi.stubGlobal("fetch", async (url: string) => {
    const parsed = new URL(url, "http://localhost");
    const path = parsed.pathname.replace("/api/v1", "");
    if (path.endsWith("/readiness")) {
      callCount += 1;
      return new Response(
        JSON.stringify({
          organization_id: 9001,
          school_id: 17,
          summary: {
            mandatory_total: 4,
            mandatory_complete: 2,
            recommended_total: 2,
            recommended_complete: 1,
            optional_total: 1,
            optional_complete: 0,
            undetermined_total: 0,
            undetermined_complete: 0,
            restricted_count: 1,
            overall_mandatory_ready: false,
          },
          rules: [
            {
              rule_id: "RDY-01",
              category: "IDENTITY",
              description: "School operational status and timezone",
              applicability: "MANDATORY",
              status: "COMPLETE",
              evidence_summary: "Active in Asia/Kolkata.",
              missing_requirement: null,
              recommended_action: null,
              capability_id: "school.profile",
            },
            {
              rule_id: "RDY-03",
              category: "CAMPUS",
              description: "Active School-Campus assignment",
              applicability: "MANDATORY",
              status: "INCOMPLETE",
              evidence_summary: "No active campus assignment.",
              missing_requirement: "Assign at least one active campus.",
              recommended_action: "Assign a campus.",
              capability_id: "school.campuses",
            },
            {
              rule_id: "RDY-13",
              category: "POLICIES",
              description: "School operational settings and policies",
              applicability: "RECOMMENDED",
              status: "RESTRICTED",
              evidence_summary: "Insufficient permission to inspect this capability.",
              missing_requirement: null,
              recommended_action: null,
              capability_id: "school.policies",
            },
          ],
          future_modules: {},
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    return new Response(JSON.stringify({}), { status: 200 });
  });
}

function mount(permissions: string[]) {
  const data = createData();
  const trust = data.organizations[0] as Organization;
  const me = meFor(data);
  me.memberships = [
    {
      ...me.memberships[0],
      organization_id: trust.id,
      tenant_permissions: [],
      school_permissions: { "17": permissions },
    },
  ];
  navigation.params = { trustId: String(trust.id), schoolId: "17" };
  return render(
    <SessionContext.Provider
      value={{
        status: { state: "ready", me },
        retry: () => {},
        signOut: async () => ({ ok: true, data: { status: "signed_out" } }),
      }}
    >
      <TrustProvider value={{ trust, reload: async () => {} }}>
        <SchoolReadinessView />
      </TrustProvider>
    </SessionContext.Provider>,
  );
}

beforeEach(() => {
  stubApi();
});

describe("SCH-033 School Setup Readiness", () => {
  it("highlights Setup Readiness without highlighting School Profile", () => {
    const data = createData();
    const me = meFor(data);
    const membership = {
      ...me.memberships[0],
      organization_id: 9001,
      tenant_permissions: [],
      school_permissions: { "17": ["school.view"] },
    };
    const nav = buildSchoolNav({
      orgId: 9001,
      membership,
      pathname: "/trusts/9001/schools/17/readiness",
      schoolId: 17,
    });
    const items = nav.sideSections.flatMap((s) => s.items);
    expect(items.find((i) => i.label === "Setup Readiness")?.current).toBe(true);
    expect(items.find((i) => i.label === "School Profile")?.current).toBe(false);
  });

  it("renders backend summary, boundary notice, actionable link, restricted rule, and refreshes", async () => {
    const user = userEvent.setup();
    mount(["school.view", "campus.view"]);
    expect(await screen.findByText("2 of 4")).toBeTruthy();
    expect(screen.getByText(/not a certification of regulatory compliance/i)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open Campuses" })).toBeTruthy();
    expect(screen.getByText("Restricted (insufficient permission)")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Refresh readiness" }));
    await waitFor(() => expect(callCount).toBe(2));
  });
});
