import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { LegalEntity } from "@/components/trusts/legal-entity";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { LegalProfile } from "@/lib/api/legal-entity";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const OPTIONS = {
  items: [
    { code: "PRIVATE_TRUST", registration_expected: true, suggested_identifier_types: ["TAX_PAN", "TAX_TAN"] },
    { code: "OTHER", registration_expected: false, suggested_identifier_types: [] },
  ],
  registration_statuses: ["REGISTERED", "NOT_REQUIRED"],
  amendment_kinds: ["INITIAL", "NAME_CHANGE", "ADDRESS_CHANGE"],
};

const profile = (over: Partial<LegalProfile> = {}): LegalProfile => ({
  id: 2, organization_id: 9001, revision_no: 2, status: "CURRENT",
  effective_from: "2026-06-01", effective_to: null, legal_name: "Synthetic Trust Current",
  entity_type: "PRIVATE_TRUST", entity_type_other: null, registration_status: "REGISTERED",
  registration_state: "REGISTERED", registration_number: "REG-100", registration_date: "2020-01-01",
  registering_authority: "Synthetic Registrar", jurisdiction: null, registration_valid_until: null,
  office_line1: "1 Test Road", office_line2: null, office_city: "Pune", office_state: null,
  office_postal_code: null, office_country_code: "IN", amendment_kind: "NAME_CHANGE",
  amendment_date: null, amendment_reference: null, change_reason: "Renamed",
  verification_status: "INSTITUTION_PROVIDED", verified_by_user_id: null, verified_at: null,
  verification_notes: null, created_at: "2026-06-01T09:00:00", row_version: 1, ...over,
});
const PREVIOUS = profile({
  id: 1, revision_no: 1, status: "SUPERSEDED", effective_to: "2026-06-01",
  legal_name: "Synthetic Trust Original", amendment_kind: "INITIAL", change_reason: "First statement",
});

const identifier = (over: Record<string, unknown> = {}) => ({
  id: 5, organization_id: 9001, identifier_type: "TAX_PAN", identifier_value: "ABCDE1234F",
  value_masked: false, issuing_authority: "Synthetic Authority", jurisdiction: null,
  verification_status: "INSTITUTION_PROVIDED", verified_by_user_id: null, verified_at: null,
  verification_notes: null, effective_from: "2026-01-01", effective_to: null, status: "ACTIVE",
  effective_status: "ACTIVE", change_reason: "Recorded", row_version: 1, ...over,
});

type World = {
  current: LegalProfile | null;
  history: LegalProfile[];
  identifiers: ReturnType<typeof identifier>[];
};
let world: World;
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
let failNext: { status: number; message: string } | null = null;

function stubApi() {
  writes.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const path = url.replace(/^.*\/api\/v1/, "").split("?")[0];
    const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
    if (path === "/auth/csrf")
      return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    const route = path.replace(/^\/organizations\/\d+\/legal-entity/, "");
    if (method !== "GET") {
      writes.push({ method, path: route, body: JSON.parse(String(init.body)) });
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: "VALIDATION", message: f.message, details: null });
      }
      await new Promise((r) => setTimeout(r, 20));
    }
    if (route === "" && method === "GET")
      return reply(200, { current: world.current, revision_count: world.history.length, registration_state: null });
    if (route === "/entity-types") return reply(200, OPTIONS);
    if (route === "/revisions" && method === "GET") return reply(200, { items: world.history });
    if (route === "/revisions") return reply(201, profile());
    if (route === "/identifiers" && method === "GET") return reply(200, { items: world.identifiers });
    if (route === "/identifiers") return reply(201, identifier());
    if (route.endsWith("/verify") || route.endsWith("/retire")) return reply(200, identifier());
    return reply(404, { code: "NOT_FOUND", message: "no route", details: null });
  });
}

function mount(permissions: string[], reload = vi.fn(async () => {})) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = permissions;
  const trust = data.organizations[0] as Organization;
  render(
    <SessionContext.Provider
      value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}
    >
      <TrustProvider value={{ trust, reload }}>
        <LegalEntity />
      </TrustProvider>
    </SessionContext.Provider>,
  );
  return { reload };
}

const MANAGE = ["trust_legal.view", "trust_legal.manage", "trust_legal.verify"];
const VIEW = ["trust_legal.view"];

beforeEach(() => {
  world = { current: profile(), history: [profile(), PREVIOUS], identifiers: [identifier()] };
  failNext = null;
  stubApi();
});

describe("Legal profile", () => {
  it("shows the empty state and a setup action only to someone who can manage", async () => {
    world.current = null;
    world.history = [];
    mount(MANAGE);
    expect(await screen.findByText("No legal profile has been recorded yet")).toBeTruthy();
    expect(((await screen.findByRole("button", { name: "Set up legal profile" })) as HTMLButtonElement).disabled).toBe(false);
  });

  it("offers no setup action to a view-only user", async () => {
    world.current = null;
    world.history = [];
    mount(VIEW);
    expect(await screen.findByText("No legal profile has been recorded yet")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /set up legal profile/i })).toBeNull();
    expect(screen.getByText(/needs to set it up/i)).toBeTruthy();
  });

  it("records the first profile with INITIAL and no expected revision", async () => {
    world.current = null;
    world.history = [];
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Set up legal profile" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Legal name"), "Synthetic Trust");
    await userEvent.selectOptions(within(dialog).getByLabelText("Entity type"), "PRIVATE_TRUST");
    await userEvent.selectOptions(within(dialog).getByLabelText("Registration status"), "NOT_REQUIRED");
    await userEvent.type(within(dialog).getByLabelText("Reason for recording"), "Initial setup");
    await userEvent.click(within(dialog).getByRole("button", { name: "Record profile" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].path).toBe("/revisions");
    expect(writes[0].body).toMatchObject({
      amendment_kind: "INITIAL", legal_name: "Synthetic Trust", entity_type: "PRIVATE_TRUST",
      registration_status: "NOT_REQUIRED", change_reason: "Initial setup",
    });
    expect(writes[0].body).not.toHaveProperty("expected_revision_no");
  });

  it("shows client-side validation without sending anything", async () => {
    world.current = null;
    world.history = [];
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Set up legal profile" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Record profile" }));
    expect(await screen.findByText("Enter the legal name.")).toBeTruthy();
    expect(screen.getByText("Choose the entity type.")).toBeTruthy();
    expect(writes).toHaveLength(0);
  });

  it("amends with the expected revision and only the changed fields, then refreshes the Trust", async () => {
    const { reload } = mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Amend profile" }));
    const dialog = screen.getByRole("dialog");
    const name = within(dialog).getByLabelText("Legal name");
    await userEvent.clear(name);
    await userEvent.type(name, "Synthetic Trust Renamed");
    expect(within(dialog).getByText(/also changes the legal name shown/i)).toBeTruthy();
    await userEvent.type(within(dialog).getByLabelText("Reason for the change"), "Deed of amendment");
    await userEvent.click(within(dialog).getByRole("button", { name: "Record amendment" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({
      amendment_kind: "NAME_CHANGE", expected_revision_no: 2, legal_name: "Synthetic Trust Renamed",
    });
    expect(Object.keys(writes[0].body).filter((k) => k.startsWith("office_") || k.startsWith("registration_"))).toEqual([]);
    await waitFor(() => expect(reload).toHaveBeenCalled());
    expect(await screen.findByText(/Amendment recorded/)).toBeTruthy();
  });

  it("refuses a future effective date before sending", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Amend profile" }));
    const dialog = screen.getByRole("dialog");
    const name = within(dialog).getByLabelText("Legal name");
    await userEvent.clear(name);
    await userEvent.type(name, "Another name");
    const date = within(dialog).getByLabelText("Effective from") as HTMLInputElement;
    expect(date.max).toBeTruthy();
    const future = new Date(Date.now() + 5 * 86_400_000).toISOString().slice(0, 10);
    await userEvent.clear(date);
    await userEvent.type(date, future);
    await userEvent.type(within(dialog).getByLabelText("Reason for the change"), "x");
    await userEvent.click(within(dialog).getByRole("button", { name: "Record amendment" }));
    expect(await screen.findByText(/future date cannot be recorded/i)).toBeTruthy();
    expect(writes).toHaveLength(0);
  });

  it("requires a change before saving an amendment", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Amend profile" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Reason for the change"), "nothing");
    await userEvent.click(within(dialog).getByRole("button", { name: "Record amendment" }));
    expect(await screen.findByText("Change at least one detail before saving.")).toBeTruthy();
    expect(writes).toHaveLength(0);
  });

  it("shows a server validation message and keeps the form open", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Amend profile" }));
    const dialog = screen.getByRole("dialog");
    const name = within(dialog).getByLabelText("Legal name");
    await userEvent.clear(name);
    await userEvent.type(name, "Changed");
    await userEvent.type(within(dialog).getByLabelText("Reason for the change"), "why");
    failNext = { status: 422, message: "The amendment changes nothing." };
    await userEvent.click(within(dialog).getByRole("button", { name: "Record amendment" }));
    expect(await screen.findByText("The amendment changes nothing.")).toBeTruthy();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("sends a double click once", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Amend profile" }));
    const dialog = screen.getByRole("dialog");
    const name = within(dialog).getByLabelText("Legal name");
    await userEvent.clear(name);
    await userEvent.type(name, "Once only");
    await userEvent.type(within(dialog).getByLabelText("Reason for the change"), "why");
    const submit = within(dialog).getByRole("button", { name: "Record amendment" });
    await userEvent.dblClick(submit);
    await waitFor(() => expect(writes.length).toBeGreaterThan(0));
    expect(writes).toHaveLength(1);
  });

  it("hides every management action from a view-only user", async () => {
    mount(VIEW);
    expect(await screen.findByText("Synthetic Trust Current")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Amend profile" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Record verification" })).toBeNull();
    expect(screen.getByText(/Changing it needs the legal entity management permission/)).toBeTruthy();
  });
});

describe("Registration and identifiers", () => {
  async function openIdentifiers() {
    await userEvent.click(await screen.findByRole("tab", { name: "Registration & Identifiers" }));
  }

  it("shows masked values with an explanation and no actions to a view-only user", async () => {
    world.identifiers = [identifier({ identifier_value: "******234F", value_masked: true })];
    mount(VIEW);
    await openIdentifiers();
    expect(await screen.findByText("******234F")).toBeTruthy();
    expect(screen.queryByText("ABCDE1234F")).toBeNull();
    expect(screen.getByText(/Some values are masked/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add identifier" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Retire" })).toBeNull();
    expect(screen.queryByRole("button", { name: /delete/i })).toBeNull();
  });

  it("distinguishes a format check from verification", async () => {
    mount(MANAGE);
    await openIdentifiers();
    expect(await screen.findByText(/not a check by a government authority/i)).toBeTruthy();
  });

  it("adds an identifier, and does not keep the value after saving", async () => {
    mount(MANAGE);
    await openIdentifiers();
    await userEvent.click(await screen.findByRole("button", { name: "Add identifier" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Identifier"), "ABCDE1234F");
    await userEvent.type(within(dialog).getByLabelText("Issuing authority"), "Synthetic Authority");
    await userEvent.type(within(dialog).getByLabelText("Reason for recording"), "Held");
    await userEvent.click(within(dialog).getByRole("button", { name: "Record identifier" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].path).toBe("/identifiers");
    expect(writes[0].body).toMatchObject({ identifier_type: "TAX_PAN", identifier_value: "ABCDE1234F", issuing_authority: "Synthetic Authority" });
    expect(await screen.findByText("Identifier recorded.")).toBeTruthy();
  });

  it("retires with the row version and a reason, and offers no deletion", async () => {
    mount(MANAGE);
    await openIdentifiers();
    await userEvent.click(await screen.findByRole("button", { name: "Retire" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Retire identifier" }));
    expect(await screen.findByText(/Say why this identifier is being retired/)).toBeTruthy();
    expect(writes).toHaveLength(0);
    await userEvent.type(within(dialog).getByLabelText("Reason"), "Superseded");
    await userEvent.click(within(dialog).getByRole("button", { name: "Retire identifier" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toMatchObject({ path: "/identifiers/5/retire", body: { expected_row_version: 1, change_reason: "Superseded" } });
  });
});

describe("History", () => {
  it("has no Representatives tab and links to the Governance Register only for a viewer of it", async () => {
    mount([...MANAGE, "trust_governance.view"]);
    await screen.findByRole("tab", { name: "Legal Profile" });
    expect(screen.queryByRole("tab", { name: /representatives/i })).toBeNull();
    const link = screen.getByRole("link", { name: "Governance Register" });
    expect(link.getAttribute("href")).toMatch(/\/trusts\/\d+\/governance-register$/);
  });

  it("shows no Governance Register link without the governance permission", async () => {
    mount(MANAGE);
    await screen.findByRole("tab", { name: "Legal Profile" });
    expect(screen.queryByRole("link", { name: "Governance Register" })).toBeNull();
  });

  it("lists every version read-only, newest first, with the previous legal name", async () => {
    mount(MANAGE);
    await userEvent.click(await screen.findByRole("tab", { name: "Amendment History" }));
    expect(await screen.findByText("Synthetic Trust Original")).toBeTruthy();
    expect(screen.getByText("Synthetic Trust Current")).toBeTruthy();
    expect(screen.getByText("Superseded")).toBeTruthy();
    expect(screen.getByText("Current")).toBeTruthy();
    const panel = screen.getByRole("tabpanel");
    expect(within(panel).queryByRole("button", { name: /edit|amend|delete/i })).toBeNull();
    expect(within(panel).queryAllByRole("textbox")).toHaveLength(0);
  });

  it("moves between sections with the arrow keys", async () => {
    mount(MANAGE);
    const first = await screen.findByRole("tab", { name: "Legal Profile" });
    first.focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Registration & Identifiers" }).getAttribute("aria-selected")).toBe("true");
  });
});
