import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TrustBranding } from "@/components/trusts/trust-branding";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import type { BrandingProfile, LogoVersion, SchoolEffectiveBranding, TrustIdentity } from "@/lib/api/trust-branding";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const profile = (over: Partial<BrandingProfile> = {}): BrandingProfile => ({
  id: 1, organization_id: 9001, version_number: 1, display_name: "Synthetic Trust", secondary_display_name: null, tagline: "Learning for all",
  primary_color_hex: "#102C59", secondary_color_hex: null, accent_color_hex: null, logo_document_id: 3, logo_version_id: 11,
  header_text: null, footer_text: null, letterhead_json: { layout: "CENTERED" }, contact_override_json: { website: "https://trust.example" },
  effective_from: "2026-04-01", effective_to: null, status: "ACTIVE", change_reason: "Initial", created_by_user_id: 1, replaces_profile_id: null,
  created_at: "2026-04-01T00:00:00Z", updated_at: null, row_version: 2, ...over,
});
const identity = (over: Partial<TrustIdentity> = {}): TrustIdentity => ({
  as_of: "2026-12-18", branding_profile_id: 1, branding_version_number: 1, display_name: "Synthetic Trust", display_name_source: "BRANDING",
  secondary_display_name: null, registered_name: "Synthetic Charitable Trust", registered_name_source: "LEGAL_PROFILE", legal_profile_id: 4,
  address_lines: ["1 Registered Road"], address_source: "LEGAL_PROFILE", telephone: null, email: null, website: "https://trust.example",
  header_text: null, footer_text: null, letterhead: { layout: "CENTERED" }, logo: { document_id: 3, version_id: 11, version_number: 1, media_type: "image/png" },
  primary_color_hex: "#102C59", secondary_color_hex: null, accent_color_hex: null, tagline: "Learning for all", ...over,
});
const logo = (over: Partial<LogoVersion> = {}): LogoVersion => ({
  document_id: 3, version_id: 11, version_number: 1, media_type: "image/png", file_size_bytes: 2048, scan_status: "CLEAN",
  uploaded_at: "2026-04-01T00:00:00Z", change_reason: "First logo", used_by_branding: true, ...over,
});
const effective = (over: Partial<SchoolEffectiveBranding> = {}): SchoolEffectiveBranding => ({
  as_of: "2026-12-18", school_profile_id: null, trust_profile_id: 1, values: { logo: { version_id: 11 }, primary_color_hex: "#102C59", secondary_color_hex: null, accent_color_hex: null, tagline: "School tagline" },
  sources: { logo: "TRUST", primary_color_hex: "TRUST", secondary_color_hex: "NONE", accent_color_hex: "NONE", tagline: "SCHOOL" },
  identity: { legal_name: "Alpha Legal Name", display_name: "Alpha", address: ["Alpha Road"], telephone: "+91 1", email: "a@school.example", source: "SCHOOL" }, ...over,
});

let profiles: BrandingProfile[];
let ident: TrustIdentity;
let logos: LogoVersion[];
const writes: { method: string; path: string; body: unknown }[] = [];
let failNext: { status: number; message: string } | null = null;

function stubApi() {
  writes.length = 0;
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:logo", revokeObjectURL: () => {} }));
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const path = full.split("?")[0];
    const reply = (status: number, b: unknown) => new Response(JSON.stringify(b), { status });
    if (path === "/auth/csrf") return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    const route = path.replace(/^\/organizations\/\d+/, "");
    if (method !== "GET") {
      const body = init.body instanceof FormData ? Object.fromEntries(init.body.entries()) : JSON.parse(String(init.body));
      writes.push({ method, path: route, body });
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: "X", message: f.message, details: null });
      }
      await new Promise((r) => setTimeout(r, 20));
      if (route === "/trust-branding/logo") return reply(201, logo({ version_id: 12, version_number: 2, used_by_branding: false }));
      if (route === "/trust-branding") return reply(201, profile({ id: 9, version_number: 2, status: "DRAFT" }));
      return reply(200, profile({ id: 9, version_number: 2, status: "ACTIVE" }));
    }
    if (route === "/trust-branding") return reply(200, { items: profiles });
    if (route === "/trust-branding/identity") return reply(200, ident);
    if (route === "/trust-branding/logo/versions") return reply(200, { items: logos });
    if (route === "/trust-branding/logo") return new Response(new Blob(["x"], { type: "image/png" }), { status: 200, headers: { "content-disposition": 'inline; filename="logo.png"' } });
    if (route === "/schools") return reply(200, { items: [{ id: 5, display_name: "Alpha" }, { id: 6, display_name: "Beta" }], total: 2, limit: 100, offset: 0 });
    if (route === "/schools/5/branding/effective") return reply(200, effective());
    if (route === "/schools/6/branding/effective")
      return reply(200, effective({ school_profile_id: 4, sources: { logo: "NONE", primary_color_hex: "SCHOOL", secondary_color_hex: "NONE", accent_color_hex: "NONE", tagline: "SCHOOL" }, values: { logo: null, primary_color_hex: "#AA3300", tagline: "Beta own" }, identity: { legal_name: "Beta Legal Name", display_name: "Beta", address: [], source: "SCHOOL" } }));
    if (route === "/schools/5/branding/effective/logo") return new Response(new Blob(["x"], { type: "image/png" }), { status: 200 });
    return reply(404, { code: "NOT_FOUND", message: "no route", details: null });
  });
}

function mount(permissions: string[]) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = permissions;
  render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust: data.organizations[0] as Organization, reload: async () => {} }}>
        <TrustBranding />
      </TrustProvider>
    </SessionContext.Provider>,
  );
}

const MANAGE = ["trust_branding.view", "trust_branding.manage"];
const VIEW = ["trust_branding.view"];
const dlg = () => screen.getByRole("dialog");

beforeEach(() => {
  profiles = [profile()];
  ident = identity();
  logos = [logo()];
  failNext = null;
  stubApi();
});
afterEach(() => vi.unstubAllGlobals());

describe("Current branding", () => {
  it("shows the presentation in effect apart from the legal identity, and no unsupported override", async () => {
    mount(VIEW);
    expect(await screen.findByText("Official presentation preview")).toBeTruthy();
    expect(screen.getAllByText("Synthetic Trust").length).toBeGreaterThan(0);
    expect(screen.getByText(/does not change the VEENAKSHARA/)).toBeTruthy();
    expect(screen.getByText(/Synthetic Charitable Trust \(legal profile\)/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /Open Legal Entity/ })).toBeTruthy();
    expect(screen.queryByText(/override|mandatory|force/i)).toBeNull();
    expect(screen.queryByRole("button", { name: /New branding version|Create branding/ })).toBeNull();
    expect(screen.getByText(/needs the Trust branding management permission/)).toBeTruthy();
  });

  it("offers setup when no branding is in effect, validates, and creates a draft", async () => {
    profiles = [];
    ident = identity({ branding_profile_id: null, branding_version_number: null, display_name: "Synthetic Charitable Trust", display_name_source: "ORGANIZATION", logo: null, primary_color_hex: null, tagline: null });
    mount(MANAGE);
    expect(await screen.findByText("No branding is in effect")).toBeTruthy();
    await userEvent.click(screen.getAllByRole("button", { name: "Create branding" })[0]);
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create draft" }));
    expect(within(dlg()).getByText("Enter the display name.")).toBeTruthy();
    expect(within(dlg()).getByText("Give the reason for this version.")).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText("Display name"), { target: { value: "Synthetic Trust" } });
    fireEvent.change(within(dlg()).getByLabelText(/^Primary colour/), { target: { value: "blue" } });
    fireEvent.change(within(dlg()).getByLabelText("Reason for this version"), { target: { value: "Initial branding" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create draft" }));
    expect(within(dlg()).getByText(/#RRGGBB, for example/)).toBeTruthy();
    expect(writes).toHaveLength(0);
    fireEvent.change(within(dlg()).getByLabelText(/^Primary colour/), { target: { value: "#102C59" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ method: "POST", path: "/trust-branding", body: { display_name: "Synthetic Trust", primary_color_hex: "#102C59", change_reason: "Initial branding", effective_to: null } });
    expect(await screen.findByText(/Draft version 2 created. It applies only after it is activated./)).toBeTruthy();
  });

  it("shows server refusals in the dialog and leaves it open", async () => {
    profiles = [];
    ident = identity({ branding_profile_id: null, branding_version_number: null, logo: null });
    mount(MANAGE);
    await userEvent.click((await screen.findAllByRole("button", { name: "Create branding" }))[0]);
    fireEvent.change(within(dlg()).getByLabelText("Display name"), { target: { value: "Synthetic Trust" } });
    fireEvent.change(within(dlg()).getByLabelText("Reason for this version"), { target: { value: "Why" } });
    failNext = { status: 422, message: "The legal name cannot be set by branding." };
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create draft" }));
    expect(await within(dlg()).findByText(/legal name cannot be set by branding/)).toBeTruthy();
  });
});

describe("Branding history", () => {
  beforeEach(() => {
    profiles = [
      profile({ id: 5, version_number: 5, status: "DRAFT", effective_from: "2026-12-01", display_name: "Draft five" }),
      profile({ id: 4, version_number: 4, status: "ACTIVE", effective_from: "2027-04-01", display_name: "Future four" }),
      profile({ id: 3, version_number: 3, status: "RETIRED", display_name: "Retired three" }),
      profile({ id: 2, version_number: 2, status: "ACTIVE", effective_from: "2026-01-01", effective_to: "2026-04-01", display_name: "Old two" }),
      profile({ id: 1, version_number: 1, status: "ACTIVE", display_name: "Current one" }),
    ];
  });

  it("labels each version from the server's own in-effect answer and offers only suitable actions", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("tab", { name: "Branding History" }));
    const row = (name: string) => screen.getByRole("row", { name: new RegExp(name) });
    expect(within(row("Current one")).getByText("In effect")).toBeTruthy();
    expect(within(row("Future four")).getByText("Scheduled")).toBeTruthy();
    expect(within(row("Old two")).getByText("Superseded")).toBeTruthy();
    expect(within(row("Retired three")).getByText("Retired")).toBeTruthy();
    expect(within(row("Draft five")).getByText("Draft")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Edit version 5" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Activate version 5" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retire version 4" })).toBeTruthy();
    for (const n of [1, 2, 3]) expect(screen.queryByRole("button", { name: `Edit version ${n}` })).toBeNull();
    for (const n of [1, 2, 3]) expect(screen.queryByRole("button", { name: `Retire version ${n}` })).toBeNull();
    expect(screen.queryByRole("button", { name: /Delete/ })).toBeNull();
  });

  it("is read-only for a view-only user", async () => {
    mount(VIEW);
    await userEvent.click(await screen.findByRole("tab", { name: "Branding History" }));
    await screen.findByRole("button", { name: "View version 5" });
    expect(screen.queryByRole("button", { name: /Edit|Activate|Retire|New version|Create branding/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "View version 1" }));
    expect(within(dlg()).getByText("Read-only record.")).toBeTruthy();
    expect(within(dlg()).getByText("Initial")).toBeTruthy();
  });

  it("activates a draft with the version it read, optionally replacing the earlier one", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("tab", { name: "Branding History" }));
    await userEvent.click(await screen.findByRole("button", { name: "Activate version 5" }));
    await userEvent.click(within(dlg()).getByLabelText(/End the earlier active version/));
    await userEvent.click(within(dlg()).getByRole("button", { name: "Activate" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/trust-branding/5/activate", body: { expected_row_version: 2, replace_active: true } });
    expect(await screen.findByText(/activated/)).toBeTruthy();
  });

  it("reports an overlap refusal and changes nothing", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("tab", { name: "Branding History" }));
    await userEvent.click(await screen.findByRole("button", { name: "Activate version 5" }));
    failNext = { status: 409, message: "An active version already covers this period." };
    await userEvent.click(within(dlg()).getByRole("button", { name: "Activate" }));
    expect(await within(dlg()).findByText(/already covers this period/)).toBeTruthy();
  });

  it("starts a new version from an earlier one, because an activated version is never edited", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("tab", { name: "Branding History" }));
    await userEvent.click(await screen.findByRole("button", { name: "New version from version 1" }));
    expect((within(dlg()).getByLabelText("Display name") as HTMLInputElement).value).toBe("Current one");
    expect((within(dlg()).getByLabelText("Website (optional)") as HTMLInputElement).value).toBe("https://trust.example");
    expect(within(dlg()).getByText(/recorded as a new version; earlier versions are kept unchanged/)).toBeTruthy();
  });
});

describe("Logo and presentation identity", () => {
  it("rejects an unsupported or oversized file without contacting the server", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("tab", { name: "Logo and Presentation Identity" }));
    expect(await screen.findByText(/Accepted: PNG or JPEG. Largest file: 5 MB/)).toBeTruthy();
    const input = screen.getByLabelText("Logo file") as HTMLInputElement;
    fireEvent.change(screen.getByLabelText("Reason for this logo"), { target: { value: "New logo" } });
    fireEvent.change(input, { target: { files: [new File(["x"], "logo.gif", { type: "image/gif" })] } });
    await userEvent.click(screen.getByRole("button", { name: "Upload logo" }));
    expect(screen.getByText("This file is not a PNG or JPEG image.")).toBeTruthy();
    fireEvent.change(input, { target: { files: [new File([new Uint8Array(5 * 1024 * 1024 + 1)], "big.png", { type: "image/png" })] } });
    await userEvent.click(screen.getByRole("button", { name: "Upload logo" }));
    expect(screen.getByText("This file is larger than 5 MB.")).toBeTruthy();
    expect(writes).toHaveLength(0);
  });

  it("uploads one logo once, with its reason, and says it is not applied until a version uses it", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("tab", { name: "Logo and Presentation Identity" }));
    fireEvent.change(await screen.findByLabelText("Reason for this logo"), { target: { value: "New logo" } });
    fireEvent.change(screen.getByLabelText("Logo file"), { target: { files: [new File(["x"], "logo.png", { type: "image/png" })] } });
    const button = screen.getByRole("button", { name: "Upload logo" });
    await userEvent.click(button);
    await userEvent.click(button);
    await screen.findByText(/Logo version 2 uploaded/);
    expect(writes).toHaveLength(1);
    expect(writes[0].path).toBe("/trust-branding/logo");
    expect(writes[0].body).toMatchObject({ change_reason: "New logo" });
    expect(screen.getByText(/applies only after a branding version that uses it is activated/)).toBeTruthy();
  });

  it("shows server refusal of a logo and keeps earlier logo versions", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("tab", { name: "Logo and Presentation Identity" }));
    fireEvent.change(await screen.findByLabelText("Reason for this logo"), { target: { value: "Bad" } });
    fireEvent.change(screen.getByLabelText("Logo file"), { target: { files: [new File(["x"], "logo.png", { type: "image/png" })] } });
    failNext = { status: 422, message: "The file content is not a valid PNG." };
    await userEvent.click(screen.getByRole("button", { name: "Upload logo" }));
    expect(await screen.findByText(/not a valid PNG/)).toBeTruthy();
    expect(screen.getByText("Logo version 1")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Delete|Remove/ })).toBeNull();
  });

  it("gives a view-only user the logo and its versions but no upload", async () => {
    mount(VIEW);
    await userEvent.click(await screen.findByRole("tab", { name: "Logo and Presentation Identity" }));
    await screen.findByText("Logo versions");
    expect(screen.queryByLabelText("Logo file")).toBeNull();
    expect(screen.getByText("In a branding version")).toBeTruthy();
  });

  it("shows School precedence and fallback beside the School's unchanged legal identity", async () => {
    mount(VIEW);
    await userEvent.click(await screen.findByRole("tab", { name: "Logo and Presentation Identity" }));
    fireEvent.change(await screen.findByLabelText("School"), { target: { value: "5" } });
    const region = await screen.findByLabelText("School branding resolution");
    expect(within(region).getAllByText("Trust fallback").length).toBeGreaterThan(0);
    expect(within(region).getByText("School’s own")).toBeTruthy();
    expect(within(region).getByText("Alpha Legal Name")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("School"), { target: { value: "6" } });
    await waitFor(() => expect(screen.getByText("Beta Legal Name")).toBeTruthy());
    expect(within(screen.getByLabelText("School branding resolution")).queryByText("Trust fallback")).toBeNull();
    expect(screen.queryByText("Alpha Legal Name")).toBeNull();
  });
});
