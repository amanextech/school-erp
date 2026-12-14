import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PlatformEntry } from "@/components/auth/entry";
import { OwnerOnly, PlatformArea } from "@/components/platform/gate";
import { PlatformAccount } from "@/components/platform/pages/account";
import { LegalDocuments } from "@/components/platform/pages/legal";
import { OnboardSchoolWizard, RegisterTrustWizard } from "@/components/platform/pages/onboarding";
import { PlatformOperators } from "@/components/platform/pages/operators";
import { PlatformOverview } from "@/components/platform/pages/overview";
import { AuditLogs, SupportAccess } from "@/components/platform/pages/governance";
import { OrganizationDetails, OrganizationsDirectory, SchoolDetails, SchoolsDirectory } from "@/components/platform/pages/registry";
import { PlatformShell, displayName, inSection } from "@/components/platform/shell";

import { mockApi } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

/** PLATFORM-ADMIN-UI-013: shared Platform shell, page gates and connected pages. */

function owner() {
  const api = mockApi();
  api.data.persona = "owner";
  return api;
}

function renderPage(ui: React.ReactNode, path: string) {
  navigation.pathname = path;
  return render(<PlatformShell>{ui}</PlatformShell>);
}

beforeEach(() => {
  navigation.replace.mockClear();
  navigation.push.mockClear();
  navigation.search = new URLSearchParams();
  navigation.params = {};
  window.sessionStorage.clear();
});

describe("Platform shell", () => {
  it("shows the profile display name, five top links, the colored sidebar and the canonical footer", async () => {
    owner();
    renderPage(
      <PlatformEntry>
        <PlatformOverview />
      </PlatformEntry>,
      "/platform",
    );

    expect(await screen.findByRole("heading", { level: 1, name: "Platform Overview" })).toBeTruthy();
    // Display name from the profile (first + last name); never the login email.
    expect(screen.getByTestId("operator-display-name").textContent).toBe("Synthetic User");
    const header = screen.getByTestId("platform-header");
    expect(within(header).queryByText(/owner@platform\.example\.test/)).toBeNull();

    const top = screen.getByRole("navigation", { name: "Platform shortcuts" });
    expect(within(top).getAllByRole("link").map((link) => link.textContent)).toEqual([
      "Overview",
      "Organizations",
      "Schools",
      "Operators",
      "Legal",
    ]);
    expect(within(top).getByRole("link", { name: "Overview" }).getAttribute("aria-current")).toBe("page");

    const sidebar = screen.getByTestId("platform-sidebar");
    const labels = within(sidebar)
      .getAllByRole("link")
      .map((link) => link.getAttribute("aria-label"));
    expect(labels).toEqual([
      "Overview",
      "Organizations",
      "Schools",
      "Platform Operators",
      "Legal Documents",
      "Support Access",
      "Audit Logs",
      "Emergency & Recovery",
      "Approvals Overview",
      "Configuration",
      "My Account",
    ]);
    expect(within(sidebar).getByRole("button", { name: "Sign Out" })).toBeTruthy();
    // Every sidebar entry is an SVG icon, not a letter or emoji.
    expect(sidebar.querySelectorAll("a svg").length).toBe(11);

    const footer = screen.getByTestId("legal-footer");
    expect(footer.getAttribute("data-variant")).toBe("platform");
    const legal = within(footer).getAllByRole("link");
    expect(legal.map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
      ["Privacy Policy", "/legal/privacy-policy?from=platform"],
      ["Terms of Service", "/legal/terms-of-service?from=platform"],
      ["Cookie Policy", "/legal/cookie-policy?from=platform"],
      ["Data Collection Notice", "/legal/data-collection-notice?from=platform"],
      ["Data Rights & Grievance", "/legal/data-rights-and-grievance?from=platform"],
      ["Security & Privacy", "/legal/security-and-privacy?from=platform"],
      ["Acceptable Use Policy", "/legal/acceptable-use-policy?from=platform"],
    ]);
    for (const link of legal) {
      expect(link.getAttribute("target")).toBe("_blank");
      expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    }
    expect(footer.textContent).toContain("VEENAKSHARA is a product of AMANEX Tech Services LLP.");
    expect(footer.textContent).toContain(`© ${new Date().getFullYear()} AMANEX Tech Services LLP. All rights reserved.`);
    expect(screen.getAllByTestId("legal-footer")).toHaveLength(1);
  });

  it("shows the Overview metrics and recent activity from the platform APIs (GROUP-C)", async () => {
    const api = owner();
    renderPage(
      <PlatformEntry>
        <PlatformOverview />
      </PlatformEntry>,
      "/platform",
    );
    await waitFor(() => expect(screen.getAllByTestId("platform-metric")[0].textContent).toContain("2"));
    const metrics = screen.getAllByTestId("platform-metric");
    expect(metrics.map((m) => m.querySelector(".pa-metric-num")?.textContent)).toEqual(["2", "1", "1", "0"]);
    expect(metrics[3].textContent).toContain("0 onboarding · 0 operator activation");
    expect((await screen.findAllByTestId("recent-activity-row")).length).toBe(2);
    expect(api.calls.some((c) => c.path === "/platform/metrics")).toBe(true);
    expect(api.calls.some((c) => c.path.startsWith("/platform/audit-events?"))).toBe(true);
  });

  it("leaves Overview metrics empty when the operator may not read them", async () => {
    const api = owner();
    api.fail("GET /platform/metrics", 403);
    renderPage(
      <PlatformEntry>
        <PlatformOverview />
      </PlatformEntry>,
      "/platform",
    );
    await waitFor(() => expect(api.calls.some((c) => c.path === "/platform/metrics")).toBe(true));
    for (const metric of await screen.findAllByTestId("platform-metric")) expect(metric.textContent).toContain("—");
  });

  it("collapses the sidebar to icons and keeps that for the browser session", async () => {
    owner();
    renderPage(<PlatformArea><PlatformOperators /></PlatformArea>, "/platform/operators");
    const toggle = await screen.findByRole("button", { name: "Collapse sidebar" });
    expect(screen.getByTestId("platform-sidebar").getAttribute("data-collapsed")).toBe("false");
    fireEvent.click(toggle);
    expect(screen.getByTestId("platform-sidebar").getAttribute("data-collapsed")).toBe("true");
    expect(window.sessionStorage.getItem("veenakshara-platform-sidebar-collapsed")).toBe("true");
    expect(screen.getByRole("button", { name: "Expand sidebar" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Expand sidebar" }));
    expect(window.sessionStorage.getItem("veenakshara-platform-sidebar-collapsed")).toBe("false");
  });

  it("falls back to a neutral label, never the email, when the profile has no name", () => {
    const me = { user: { first_name: null, last_name: "  " } } as unknown as Parameters<typeof displayName>[0];
    expect(displayName(me)).toBeNull();
    expect(displayName({ user: { first_name: "Amit", last_name: "Kadia" } } as Parameters<typeof displayName>[0])).toBe("Amit Kadia");
  });

  it("marks only the current section", () => {
    expect(inSection("/platform", "/platform")).toBe(true);
    expect(inSection("/platform/legal", "/platform")).toBe(false);
    expect(inSection("/platform/organizations/12", "/platform/organizations")).toBe(true);
    expect(inSection("/platform/organizationsx", "/platform/organizations")).toBe(false);
  });

  it("shows no navigation or workspace to a signed-out visitor at /platform", async () => {
    const api = mockApi();
    api.data.persona = "signed_out";
    renderPage(
      <PlatformEntry>
        <PlatformOverview />
      </PlatformEntry>,
      "/platform",
    );
    expect(await screen.findByRole("heading", { name: "Platform Administration Sign In" })).toBeTruthy();
    expect(screen.queryByTestId("platform-sidebar")).toBeNull();
    expect(screen.queryByRole("navigation", { name: "Platform shortcuts" })).toBeNull();
    expect(screen.queryByText("Platform Overview")).toBeNull();
  });
});

describe("Platform page gate", () => {
  it("sends a signed-out visitor of a Platform page to the /platform sign-in and back", async () => {
    const api = mockApi();
    api.data.persona = "signed_out";
    renderPage(<PlatformArea><PlatformOperators /></PlatformArea>, "/platform/operators");
    await waitFor(() =>
      expect(navigation.replace).toHaveBeenCalledWith("/platform?next=%2Fplatform%2Foperators"),
    );
    expect(screen.queryByText("Operator Directory")).toBeNull();
  });

  it("refuses an institutional account and shows no Platform navigation", async () => {
    mockApi(); // superadmin persona: a Trust user, not a platform operator
    renderPage(<PlatformArea><OrganizationsDirectory /></PlatformArea>, "/platform/organizations");
    expect(await screen.findByText(/Platform Administration is restricted to platform operators/)).toBeTruthy();
    expect(screen.queryByTestId("platform-sidebar")).toBeNull();
    expect(screen.queryByTestId("organization-directory")).toBeNull();
  });
});

describe("Platform pages use real data only", () => {
  it("lists organizations from the platform registry, never an institution's records", async () => {
    const api = owner();
    renderPage(<PlatformArea><OrganizationsDirectory /></PlatformArea>, "/platform/organizations");
    const rows = await screen.findAllByTestId("organization-row");
    expect(rows.map((r) => r.querySelector("strong")?.textContent)).toEqual(["Saraswati Vidya Mandal", "Navjivan Education Society"]);
    expect(within(rows[0]).getByRole("link", { name: "View Details" }).getAttribute("href")).toBe("/platform/organizations/9001");
    expect(api.calls.filter((call) => call.path.startsWith("/organizations"))).toEqual([]);

    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "navjivan" } });
    fireEvent.click(screen.getByRole("button", { name: /^Search$/ }));
    await waitFor(() => expect(screen.getAllByTestId("organization-row")).toHaveLength(1));
    const last = api.calls.filter((c) => c.path.startsWith("/platform/organizations?")).at(-1)!;
    expect(Object.fromEntries(new URL(last.path, "http://x").searchParams)).toEqual({ search: "navjivan", offset: "0", limit: "20" });
  });

  it("lists schools with their parent organization", async () => {
    owner();
    renderPage(<PlatformArea><SchoolsDirectory /></PlatformArea>, "/platform/schools");
    const row = await screen.findByTestId("school-row");
    expect(row.textContent).toContain("School One");
    expect(within(row).getByRole("link", { name: "Saraswati Vidya Mandal" }).getAttribute("href")).toBe("/platform/organizations/9001");
  });

  it("changes an organization's status with the registry's record version and a required reason", async () => {
    const api = owner();
    navigation.params = { organizationId: "9001" };
    renderPage(<PlatformArea><OrganizationDetails /></PlatformArea>, "/platform/organizations/9001");
    expect(await screen.findByRole("heading", { level: 2, name: "Saraswati Vidya Mandal" })).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Lifecycle" }));
    // The version is never typed: no such field exists.
    expect(screen.queryByLabelText(/record version/i)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText(/Give the reason/)).toBeTruthy();
    expect(api.writes()).toEqual([]);

    fireEvent.change(screen.getByLabelText(/Reason for change/), { target: { value: "Synthetic closure" } });
    fireEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Deactivate" }));
    await waitFor(() =>
      expect(api.writes()).toContainEqual(
        expect.objectContaining({
          method: "POST",
          path: "/organizations/9001/deactivate",
          body: { expected_row_version: 1, reason: "Synthetic closure" },
        }),
      ),
    );
  });

  it("explains a concurrent change (409) and re-reads the record", async () => {
    const api = owner();
    api.fail("POST /organizations/9001/deactivate", 409, "Changed by someone else.");
    navigation.params = { organizationId: "9001" };
    renderPage(<PlatformArea><OrganizationDetails /></PlatformArea>, "/platform/organizations/9001");
    fireEvent.click(await screen.findByRole("tab", { name: "Lifecycle" }));
    fireEvent.change(screen.getByLabelText(/Reason for change/), { target: { value: "Synthetic closure" } });
    fireEvent.click(screen.getByRole("button", { name: "Deactivate" }));
    fireEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText(/Someone changed this organization after it was loaded/)).toBeTruthy();
    expect(api.calls.filter((c) => c.path === "/platform/organizations/9001").length).toBeGreaterThan(1);
  });

  it("keeps school lifecycle unavailable pending a product decision", async () => {
    const api = owner();
    navigation.params = { schoolId: "301" };
    renderPage(<PlatformArea><SchoolDetails /></PlatformArea>, "/platform/schools/301");
    fireEvent.click(await screen.findByRole("tab", { name: "Lifecycle" }));
    expect(screen.getByTestId("lifecycle-unavailable")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Activate|Deactivate/ })).toBeNull();
    expect(api.writes()).toEqual([]);
  });

  it("lists platform operators with roles and activation, with no invitation form", async () => {
    owner();
    renderPage(<PlatformArea><PlatformOperators /></PlatformArea>, "/platform/operators");
    const row = await screen.findByTestId("operator-self-row");
    expect(row.textContent).toContain("Synthetic User");
    expect(row.textContent).toContain("Platform Owner");
    expect(row.textContent).toContain("Owner");
    expect(screen.getByTestId("operator-row").textContent).toContain("Awaiting credentials");
    expect(screen.queryByRole("button", { name: /Invite/ })).toBeNull();
  });

  it("reads platform audit events with filters and a redacted detail view", async () => {
    const api = owner();
    renderPage(<PlatformArea><AuditLogs /></PlatformArea>, "/platform/audit");
    expect(await screen.findAllByTestId("audit-row")).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("Event type"), { target: { value: "ORGANIZATIONS" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(screen.getAllByTestId("audit-row")).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "View" }));
    const detail = await screen.findByTestId("audit-detail");
    await waitFor(() => expect(detail.textContent).toContain("[redacted]"));
    expect(api.writes()).toEqual([]);
  });

  it("shows support grants as real states, with requests honestly unavailable", async () => {
    owner();
    renderPage(<PlatformArea><SupportAccess /></PlatformArea>, "/platform/support");
    expect(await screen.findByText(/no support-request workflow/)).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Active Access" }));
    expect(await screen.findByText("No active grants.")).toBeTruthy();
  });

  it("lets the Platform Owner draft, review and publish legal documents (GROUP-B-LEGAL-AND-UX-001)", async () => {
    const api = owner();
    renderPage(<PlatformArea><LegalDocuments /></PlatformArea>, "/platform/legal");
    expect(await screen.findAllByText("Version 1.0-synthetic")).toHaveLength(7);
    // The owner reads the platform library and is not told it lacks authority.
    expect(api.calls.some((call) => call.path === "/platform/legal/documents")).toBe(true);
    expect(screen.queryByText(/do not include legal administration/)).toBeNull();
    expect(screen.queryByText(/separately approved/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /New Draft/ }));
    fireEvent.change(screen.getByLabelText(/Version label/), { target: { value: "1.1" } });
    fireEvent.change(screen.getByLabelText(/^Text/), {
      target: { value: "## Changes\n\nSynthetic revision for tests." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save draft" }));

    const drafts = await screen.findByTestId("legal-drafts");
    fireEvent.click(within(drafts).getByRole("button", { name: "Review text" }));
    expect(await screen.findByText("Synthetic revision for tests.")).toBeTruthy();
    expect(within(drafts).getByRole("button", { name: /Revise as new draft/ })).toBeTruthy();

    fireEvent.click(within(drafts).getByRole("button", { name: "Publish" }));
    fireEvent.click(await screen.findByRole("button", { name: "Publish now" }));
    await waitFor(() =>
      expect(
        api.calls.some((call) => call.method === "POST" && /\/platform\/legal\/versions\/\d+\/publish$/.test(call.path)),
      ).toBe(true),
    );
    const versions = (api.data as unknown as { legalVersions: { id: number; status: string; version_label: string }[] }).legalVersions;
    expect(versions.find((v) => v.version_label === "1.1")?.status).toBe("PUBLISHED");
    // The earlier published edition is kept, not overwritten.
    expect(versions.find((v) => v.id === 700)?.status).toBe("PUBLISHED");
  });

  it("shows the profile and embeds the existing account flows", async () => {
    owner();
    renderPage(<PlatformArea><PlatformAccount /></PlatformArea>, "/platform/account");
    expect(await screen.findByRole("heading", { level: 3, name: "Synthetic User" })).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Sessions" }));
    expect(await screen.findByRole("tab", { name: "Sessions", selected: true })).toBeTruthy();
    // One page heading only: the embedded sessions list brings no second h1.
    await waitFor(() => expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1));
  });

  it("lets the operator correct their own name, and every screen re-reads it", async () => {
    const api = owner();
    renderPage(<PlatformArea><PlatformAccount /></PlatformArea>, "/platform/account");
    fireEvent.click(await screen.findByRole("button", { name: "Edit name" }));
    fireEvent.change(screen.getByLabelText(/First name/), { target: { value: "Asha" } });
    fireEvent.change(screen.getByLabelText(/Last name/), { target: { value: "Rao" } });
    fireEvent.click(screen.getByRole("button", { name: "Save name" }));
    expect(await screen.findByRole("heading", { level: 3, name: "Asha Rao" })).toBeTruthy();
    expect(api.writes()).toContainEqual(
      expect.objectContaining({ method: "PATCH", path: "/auth/me/profile", body: { first_name: "Asha", last_name: "Rao" } }),
    );
  });
});

describe("Contextual navigation (GROUP-A-UI-FIX-001)", () => {
  it("gives Register Trust an active exit on step 1, Previous Step later, and keeps entered values", async () => {
    owner();
    renderPage(<PlatformArea><RegisterTrustWizard /></PlatformArea>, "/platform/organizations/new");
    const back = await screen.findByTestId("page-back");
    expect(back.getAttribute("href")).toBe("/platform/organizations");
    expect(back.textContent).toContain("Back to Organizations");
    const cancel = screen.getByTestId("wizard-cancel");
    expect(cancel.getAttribute("href")).toBe("/platform/organizations");
    expect(cancel.hasAttribute("disabled")).toBe(false);
    expect(screen.queryByRole("button", { name: /Previous Step/ })).toBeNull();

    fireEvent.change(screen.getByLabelText(/legal name/), { target: { value: "Synthetic Seva Trust" } });
    fireEvent.change(screen.getByLabelText(/^Display name/), { target: { value: "Seva Trust" } });
    fireEvent.click(screen.getByRole("button", { name: /Continue/ }));
    expect(screen.queryByTestId("wizard-cancel")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Previous Step/ }));
    expect((screen.getByLabelText(/legal name/) as HTMLInputElement).value).toBe("Synthetic Seva Trust");
  });

  it("asks before leaving a wizard with entered details, and leaves only when confirmed", async () => {
    owner();
    renderPage(<PlatformArea><RegisterTrustWizard /></PlatformArea>, "/platform/organizations/new");
    // Nothing entered: the parent link is an ordinary link (no dialog).
    fireEvent.click(await screen.findByTestId("page-back"));
    expect(screen.queryByText("Leave without submitting?")).toBeNull();

    fireEvent.change(screen.getByLabelText(/legal name/), { target: { value: "Synthetic Seva Trust" } });
    fireEvent.click(screen.getByTestId("wizard-cancel"));
    expect(await screen.findByText("Leave without submitting?")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Stay on this page" }));
    expect(screen.queryByText("Leave without submitting?")).toBeNull();
    expect((screen.getByLabelText(/legal name/) as HTMLInputElement).value).toBe("Synthetic Seva Trust");
    expect(navigation.push).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId("page-back"));
    fireEvent.click(await screen.findByRole("button", { name: "Leave page" }));
    expect(navigation.push).toHaveBeenCalledWith("/platform/organizations");
  });

  it("gives Onboard School the same exits", async () => {
    owner();
    renderPage(<PlatformArea><OnboardSchoolWizard /></PlatformArea>, "/platform/schools/new");
    expect((await screen.findByTestId("page-back")).getAttribute("href")).toBe("/platform/schools");
    expect(screen.getByTestId("wizard-cancel").getAttribute("href")).toBe("/platform/schools");
  });

  it("returns detail pages to their directory and primary pages to the Overview", async () => {
    owner();
    navigation.params = { organizationId: "12" };
    const { unmount } = renderPage(<PlatformArea><OrganizationDetails /></PlatformArea>, "/platform/organizations/12");
    expect((await screen.findByTestId("page-back")).getAttribute("href")).toBe("/platform/organizations");
    unmount();
    renderPage(<PlatformArea><PlatformOperators /></PlatformArea>, "/platform/operators");
    expect((await screen.findByTestId("page-back")).getAttribute("href")).toBe("/platform");
  });

  it("adds no Back action to the Overview, the workspace root", async () => {
    owner();
    renderPage(<PlatformOverview />, "/platform");
    await screen.findByRole("heading", { level: 1, name: "Platform Overview" });
    expect(screen.queryByTestId("page-back")).toBeNull();
  });
});

describe("Onboarding wizards", () => {
  it("registers a Trust and appoints its first Super Administrator, without passwords", async () => {
    const api = owner();
    renderPage(<PlatformArea><RegisterTrustWizard /></PlatformArea>, "/platform/organizations/new");

    fireEvent.click(await screen.findByRole("button", { name: /Continue/ }));
    expect(screen.getByText("Enter the legal name.")).toBeTruthy();

    fireEvent.change(screen.getByLabelText(/legal name/), { target: { value: "Synthetic Seva Trust" } });
    fireEvent.change(screen.getByLabelText(/^Display name/), { target: { value: "Seva Trust" } });
    fireEvent.click(screen.getByRole("button", { name: /Continue/ }));
    fireEvent.change(screen.getByLabelText(/Email address/), { target: { value: "trustee@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: /Continue/ }));

    const review = screen.getByTestId("wizard-review");
    expect(review.textContent).toContain("Synthetic Seva Trust");
    expect(review.textContent).toContain("trustee@example.test");
    expect(screen.queryByLabelText(/password/i)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Register Trust" }));
    const result = await screen.findByTestId("wizard-result");
    await waitFor(() => expect(result.textContent).toContain("trustee@example.test"));

    const writes = api.writes();
    const register = writes.find((call) => call.path === "/organizations");
    expect(register?.body).toEqual({
      legal_name: "Synthetic Seva Trust",
      display_name: "Seva Trust",
      timezone: "Asia/Kolkata",
    });
    expect(register?.headers["Idempotency-Key"]).toBeTruthy();
    const created = api.data.organizations.at(-1)!.id;
    expect(writes.find((call) => call.path === `/organizations/${created}/super-admins/first`)?.body).toEqual({
      login_email: "trustee@example.test",
    });
  });

  it("onboards a standalone school with the approved resumable request", async () => {
    const api = owner();
    renderPage(<PlatformArea><OnboardSchoolWizard /></PlatformArea>, "/platform/schools/new");
    fireEvent.change(await screen.findByLabelText(/School name/), { target: { value: "Synthetic Vidya School" } });
    fireEvent.change(screen.getByLabelText(/^Display name/), { target: { value: "Vidya School" } });
    fireEvent.change(screen.getByLabelText(/School code/), { target: { value: "VIDYA01" } });
    fireEvent.change(screen.getByLabelText(/School contact email/), { target: { value: "office@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: /Continue/ }));
    fireEvent.change(screen.getByLabelText(/Email address/), { target: { value: "principal@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: /Continue/ }));
    fireEvent.click(screen.getByRole("button", { name: "Onboard School" }));

    const result = await screen.findByTestId("wizard-result");
    expect(result.textContent).toContain("VIDYA01");
    const onboard = api.writes().find((call) => call.path === "/organizations/standalone-school");
    expect(onboard?.body).toMatchObject({ school_code: "VIDYA01", contact_email: "office@example.test" });
    expect(onboard?.headers["Idempotency-Key"]).toBeTruthy();
  });

  it("offers the wizards to Platform Owners only", () => {
    render(
      <OwnerOnly roles={["PLATFORM_SUPPORT"]} what="register a Trust">
        <p>wizard</p>
      </OwnerOnly>,
    );
    expect(screen.queryByText("wizard")).toBeNull();
    expect(screen.getByText(/Only a Platform Owner can register a Trust/)).toBeTruthy();
  });
});
