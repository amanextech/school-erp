import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AppShell, SessionGate } from "@/components/app-shell";
import { InstitutionalEntry, PlatformEntry } from "@/components/auth/entry";
import { InstitutionalWorkspace } from "@/components/dashboard/institutional-workspace";
import { PlatformWorkspace } from "@/components/dashboard/platform-workspace";
import { PublicShell } from "@/components/public-shell";
import { homeFor } from "@/lib/api/auth";
import { entryFor, signInHref, signOutEntry } from "@/lib/entry";

import { mockApi } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

describe("Role-based routing (homeFor)", () => {
  it("routes activated platform operators to /platform, pending operators to /account/contacts, and institutional users to /dashboard", () => {
    expect(homeFor({ is_platform_operator: true, platform_activation_pending: false })).toBe(
      "/platform",
    );
    expect(homeFor({ is_platform_operator: true, platform_activation_pending: true })).toBe(
      "/account/contacts",
    );
    expect(homeFor({ is_platform_operator: false })).toBe("/dashboard");
  });
});

describe("PlatformWorkspace (/platform)", () => {
  it("renders Platform Administration sections for activated Platform Owner", async () => {
    const a = mockApi();
    a.data.persona = "owner";
    render(
      <AppShell>
        <SessionGate>
          <PlatformWorkspace />
        </SessionGate>
      </AppShell>,
    );

    expect(
      await screen.findByRole("heading", { level: 1, name: "Platform Administration" }),
    ).toBeTruthy();
    expect(screen.getByText("Organizations and Trusts")).toBeTruthy();
    expect(screen.getByText("Platform Operators")).toBeTruthy();
    expect(screen.getByText("Legal Documents")).toBeTruthy();
    expect(screen.getByText("Support and Security")).toBeTruthy();
    expect(screen.getByText("Platform Configuration")).toBeTruthy();
  });

  it("denies non-platform-operator access to /platform", async () => {
    const a = mockApi();
    a.data.persona = "superadmin";
    render(
      <AppShell>
        <SessionGate>
          <PlatformWorkspace />
        </SessionGate>
      </AppShell>,
    );

    expect(
      await screen.findByText(
        "Platform administration access is restricted to activated platform operators.",
      ),
    ).toBeTruthy();
  });
});

describe("InstitutionalWorkspace (/dashboard)", () => {
  it("renders Trust Administration workspace for Trust Super Admin", async () => {
    const a = mockApi();
    a.data.persona = "superadmin";
    render(
      <AppShell>
        <SessionGate>
          <InstitutionalWorkspace />
        </SessionGate>
      </AppShell>,
    );

    expect(
      await screen.findByRole("heading", { level: 1, name: "Trust Overview" }),
    ).toBeTruthy();
    expect(screen.getAllByText("Trust Administration").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/Saraswati Vidya Mandal/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Authorized Trust Scope")).toBeTruthy();
    expect(screen.getByText("Quick Actions")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Privacy Requests" })).toBeNull();
    expect(screen.getByRole("link", { name: "Privacy Preferences" })).toBeTruthy();
  });

  it("renders School Administration workspace for School-scoped Principal without Trust-wide admin links", async () => {
    const a = mockApi();
    a.data.persona = "viewer";
    a.data.organizations[0].organization_type = "STANDALONE_SCHOOL";
    a.data.organizations[0].display_name = "VEENAKSHARA QA School";
    render(
      <AppShell>
        <SessionGate>
          <InstitutionalWorkspace />
        </SessionGate>
      </AppShell>,
    );

    expect(
      await screen.findByRole("heading", { level: 1, name: "School Overview" }),
    ).toBeTruthy();
    expect(screen.getAllByText("School Administration").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("School Information")).toBeTruthy();
    expect(screen.getByText("Authorized School Scope")).toBeTruthy();
    expect(
      screen.getAllByRole("link", { name: /Privacy Preferences/ }).length,
    ).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText("Super Admins")).toBeNull();
    expect(screen.queryByText("Support Access")).toBeNull();
    expect(screen.queryByText("Privacy Requests")).toBeNull();
  });

  it("denies Platform Operator from institutional /dashboard", async () => {
    const a = mockApi();
    a.data.persona = "owner";
    render(
      <AppShell>
        <SessionGate>
          <InstitutionalWorkspace />
        </SessionGate>
      </AppShell>,
    );

    expect(
      await screen.findByText(
        "Platform operators do not hold institutional dashboards. Use Platform Administration.",
      ),
    ).toBeTruthy();
  });
});

describe("Two sign-in entry points (AUTH-ROUTING-001-R2)", () => {
  beforeEach(() => {
    navigation.replace.mockClear();
    navigation.search = new URLSearchParams();
  });

  it("maps protected addresses to exactly one of the two entry points", () => {
    expect(entryFor("/platform")).toBe("/platform");
    expect(entryFor("/trusts/platform")).toBe("/platform");
    expect(entryFor("/trusts/new")).toBe("/platform");
    expect(entryFor("/trusts/onboard-school")).toBe("/platform");
    expect(entryFor("/dashboard")).toBe("/");
    expect(entryFor("/trusts/9001/staff")).toBe("/");
    expect(entryFor("/account/sessions")).toBe("/");
    expect(entryFor("/platformx")).toBe("/");
    expect(signInHref("/dashboard")).toBe("/?next=%2Fdashboard");
    expect(signInHref("/platform")).toBe("/platform");
    expect(signInHref("/")).toBe("/");
    expect(signOutEntry({ is_platform_operator: true })).toBe("/platform");
    expect(signOutEntry({ is_platform_operator: false })).toBe("/");
  });

  it("shows platform sign-in at /platform and no workspace before sign-in", async () => {
    const a = mockApi();
    a.data.persona = "signed_out";
    navigation.pathname = "/platform";
    render(
      <AppShell>
        <PlatformEntry>
          <PlatformWorkspace />
        </PlatformEntry>
      </AppShell>,
    );
    expect(
      await screen.findByRole("heading", { name: "Platform Administration Sign In" }),
    ).toBeTruthy();
    expect(screen.queryByText("Organizations and Trusts")).toBeNull();
    expect(navigation.replace).not.toHaveBeenCalled();
  });

  it("shows institutional sign-in at / for a signed-out visitor", async () => {
    const a = mockApi();
    a.data.persona = "signed_out";
    render(
      <PublicShell>
        <InstitutionalEntry />
      </PublicShell>,
    );
    expect(await screen.findByRole("heading", { name: "Institutional Sign In" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Trust Management" })).toBeNull();
  });

  it("sends a signed-in institutional user from / to /dashboard", async () => {
    mockApi();
    render(
      <PublicShell>
        <InstitutionalEntry />
      </PublicShell>,
    );
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/dashboard"));
  });

  it("offers a signed-in platform operator at / only a route to /platform", async () => {
    const a = mockApi();
    a.data.persona = "owner";
    render(
      <PublicShell>
        <InstitutionalEntry />
      </PublicShell>,
    );
    const link = await screen.findByRole("link", { name: "Open Platform Administration" });
    expect(link.getAttribute("href")).toBe("/platform");
    expect(navigation.replace).not.toHaveBeenCalled();
  });

  it("denies a signed-in institutional user at /platform", async () => {
    mockApi();
    navigation.pathname = "/platform";
    render(
      <AppShell>
        <PlatformEntry>
          <PlatformWorkspace />
        </PlatformEntry>
      </AppShell>,
    );
    expect(
      await screen.findByText(/Platform Administration is restricted to platform operators/),
    ).toBeTruthy();
    expect(screen.queryByText("Organizations and Trusts")).toBeNull();
  });

  it("sends a signed-out visitor of /dashboard to the institutional entry", async () => {
    const a = mockApi();
    a.data.persona = "signed_out";
    navigation.pathname = "/dashboard";
    render(
      <AppShell>
        <SessionGate>
          <InstitutionalWorkspace />
        </SessionGate>
      </AppShell>,
    );
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/?next=%2Fdashboard"));
  });
});
