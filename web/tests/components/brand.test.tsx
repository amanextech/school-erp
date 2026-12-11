import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AppShell, SessionGate, brandContext } from "@/components/app-shell";
import { BrandEmblem, BrandIdentity, BrandLogo } from "@/design-system";
import type { Me, Membership } from "@/lib/api/auth";

import { mockApi } from "../support/harness";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

afterEach(() => {
  navigation.pathname = "/trusts/9001";
});

const membership = (id: number, name: string, extra: Partial<Membership> = {}): Membership => ({
  organization_id: id,
  legal_name: `${name} (Synthetic)`,
  display_name: name,
  organization_status: "ACTIVE",
  organization_type: "TRUST",
  membership_id: id,
  membership_status: "ACTIVE",
  tenant_permissions: [],
  school_permissions: {},
  ...extra,
});

const person = (memberships: Membership[], operator = false, pending = false) =>
  ({ is_platform_operator: operator, platform_activation_pending: pending, memberships }) as Pick<
    Me,
    "is_platform_operator" | "platform_activation_pending" | "memberships"
  >;

describe("Brand context under the product name", () => {
  const trust = membership(41, "Synthetic Valley Education Trust");
  const school = membership(42, "Synthetic Riverside Public School", {
    organization_type: "STANDALONE_SCHOOL",
  });

  it("names the Trust or school the page works in, from the user's own memberships", () => {
    const me = person([trust, school]);
    expect(brandContext("/trusts/41", me)).toBe("Synthetic Valley Education Trust");
    expect(brandContext("/trusts/41/staff/7", me)).toBe("Synthetic Valley Education Trust");
    expect(brandContext("/trusts/42/schools", me)).toBe("Synthetic Riverside Public School");
  });

  it("names nothing from an address alone, a revoked membership or a signed-out visitor", () => {
    const me = person([trust, membership(43, "Revoked Trust", { membership_status: "REVOKED" })]);
    expect(brandContext("/trusts/99", me)).toBeNull(); // not this user's organization
    expect(brandContext("/trusts/410", me)).toBeNull(); // a different number, not a prefix match
    expect(brandContext("/trusts/43", me)).toBeNull();
    expect(brandContext("/trusts", me)).toBeNull();
    expect(brandContext("/account", me)).toBeNull();
    expect(brandContext("/trusts/41", null)).toBeNull();
  });

  it("shows Platform Administration to an activated operator, never a customer name", () => {
    const operator = person([], true);
    expect(brandContext("/trusts/platform", operator)).toBe("Platform Administration");
    expect(brandContext("/trusts/41", operator)).toBe("Platform Administration");
    expect(brandContext("/account", operator)).toBe("Platform Administration");
    // An operator whose email is not verified yet holds no platform authority.
    expect(brandContext("/trusts/platform", person([], true, true))).toBeNull();
  });
});

describe("Brand components", () => {
  it("draws the full logo with its spelling as the text alternative and its own proportions", () => {
    render(<BrandLogo />);
    const logo = screen.getByRole("img", { name: "VEENAKSHARA — वीणाक्षर" });
    expect(logo.getAttribute("src")).toBe("/brand/veenakshara-logo.svg");
    expect([logo.getAttribute("width"), logo.getAttribute("height")]).toEqual(["1254", "1254"]);
  });

  it("keeps the emblem out of the accessibility tree unless it is labelled", () => {
    const { container } = render(<BrandEmblem />);
    const emblem = container.querySelector("img")!;
    expect(emblem.getAttribute("alt")).toBe("");
    expect([emblem.getAttribute("width"), emblem.getAttribute("height")]).toEqual(["778", "687"]);
  });

  it("shows the product name, and a long institution name truncated with the whole name kept", () => {
    const name = "Synthetic Shree Saraswati Vidya Mandir Higher Secondary School and Junior College";
    render(<BrandIdentity context={name} />);
    const identity = screen.getByTestId("brand-identity");
    expect(identity.textContent).toContain("VEENAKSHARA");
    const context = screen.getByTestId("brand-context");
    expect(context.getAttribute("title")).toBe(name);
    expect(context.className).toContain("truncate");
    expect(screen.getByRole("link").textContent).toBe(`VEENAKSHARA, ${name}`);
  });

  it("shows the product name alone when no institution is given", () => {
    render(<BrandIdentity />);
    expect(screen.getByTestId("brand-identity").textContent).toBe("VEENAKSHARA");
    expect(screen.queryByTestId("brand-context")).toBeNull();
  });
});

describe("Application bar branding", () => {
  const app = () =>
    render(
      <AppShell>
        <SessionGate>
          <p>private records</p>
        </SessionGate>
      </AppShell>,
    );

  it("names the current Trust, follows a switch, and names nothing after sign-out", async () => {
    mockApi();
    navigation.pathname = "/trusts/9001";
    const view = app();
    await screen.findByText("private records");
    expect(screen.getByTestId("brand-context").textContent).toContain("Saraswati Vidya Mandal");

    navigation.pathname = "/trusts/9002";
    view.rerender(
      <AppShell>
        <SessionGate>
          <p>private records</p>
        </SessionGate>
      </AppShell>,
    );
    expect(screen.getByTestId("brand-context").textContent).toContain("Navjivan Education Society");

    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(navigation.replace).toHaveBeenCalledWith("/?signed_out=1"));
    expect(screen.queryByTestId("brand-context")).toBeNull();
    expect(screen.getByTestId("brand-identity").textContent).toBe("VEENAKSHARA");
  });

  it("shows Platform Administration to the platform owner", async () => {
    const api = mockApi();
    api.data.persona = "owner";
    navigation.pathname = "/trusts/platform";
    app();
    await screen.findByText("private records");
    expect(screen.getByTestId("brand-context").textContent).toContain("Platform Administration");
  });
});

describe("Brand assets", () => {
  const read = (file: string) => readFileSync(path.join(process.cwd(), file), "utf-8");
  const svgs = ["public/brand/veenakshara-logo.svg", "public/brand/veenakshara-emblem.svg", "src/app/icon.svg"];

  it.each(svgs)("%s is plain vector artwork with no active or external content", (file) => {
    const svg = read(file);
    expect(svg).toMatch(/^<svg xmlns="http:\/\/www\.w3\.org\/2000\/svg"/);
    expect(svg).toContain("<path");
    for (const unsafe of [/<script/i, /<image/i, /<foreignObject/i, /href=/i, /\son[a-z]+=/i, /url\((?!#)/i]) {
      expect(svg).not.toMatch(unsafe);
    }
  });

  it("the emblem is the logo's own artwork above the wordmark, nothing redrawn", () => {
    const paths = (svg: string) => svg.match(/<path [^>]*\/>/g) ?? [];
    const logo = paths(read("public/brand/veenakshara-logo.svg"));
    const emblem = paths(read("public/brand/veenakshara-emblem.svg"));
    expect(emblem).toHaveLength(11);
    for (const item of emblem) expect(logo).toContain(item);
    expect(read("public/brand/veenakshara-emblem.svg")).toContain('viewBox="229 126 778 687"');
  });
});
