import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SchoolTrustTemplates } from "@/components/trusts/school-trust-templates";
import { TrustProvider } from "@/components/trusts/trust-shell";
import { TrustTemplates } from "@/components/trusts/trust-templates";
import type { Organization } from "@/lib/api/organizations";
import type { AdoptionPlan, Template, VersionDetail } from "@/lib/api/trust-templates";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";

vi.mock("next/navigation", async () => ({
  ...(await import("../support/navigation")).nextNavigationMock,
  useParams: () => ({ schoolId: "5" }),
}));

const tpl = (over: Partial<Template> = {}): Template => ({
  id: 4, organization_id: 9001, template_code: "STD", name: "Standard structure", description: "Our standard", board_id: null,
  status: "ACTIVE", has_draft: false, latest_version_number: 1, latest_published_version_id: 7,
  latest_published_version_number: 1, retired_at: null, created_by_user_id: 1, row_version: 2, ...over,
});
const product = tpl({ id: 1, organization_id: null, template_code: "CBSE", name: "Product starter" });
const ver = (over: Partial<VersionDetail> = {}): VersionDetail => ({
  id: 7, version_number: 1, version_label: "First", lifecycle: "PUBLISHED", origin_kind: "BLANK", origin_version_id: null,
  change_note: null, published_at: "2026-12-01T10:00:00Z", published_by_user_id: 1, created_by_user_id: 1, row_version: 3,
  structure: { subjects: [{ subject_code: "MATH", name: "Mathematics", category: "CORE" }] }, validation_errors: [],
  disclaimer: "A starting configuration only.", ...over,
});

let templates: Template[];
let versions: Record<number, VersionDetail>;
let plan: AdoptionPlan;
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];
let failNext: { status: number; message: string } | null = null;

function stubApi() {
  writes.length = 0;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const method = init?.method ?? "GET";
    const full = url.replace(/^.*\/api\/v1/, "");
    const path = full.split("?")[0];
    const reply = (status: number, b: unknown) => new Response(JSON.stringify(b), { status });
    if (path === "/auth/csrf") return reply(200, { csrf_token: "t", header_name: "X-CSRF-Token", expires_at: new Date(Date.now() + 3_600_000).toISOString() });
    if (path === "/auth/session") return reply(200, { id: 1 });
    const route = path.replace(/^\/organizations\/\d+/, "");
    if (method !== "GET") {
      writes.push({ method, path: route, body: JSON.parse(String(init.body)) });
      if (failNext) {
        const f = failNext;
        failNext = null;
        return reply(f.status, { code: "X", message: f.message, details: null });
      }
      await new Promise((r) => setTimeout(r, 20));
      if (route.endsWith("/preview")) return reply(200, plan);
      if (route.endsWith("/adopt")) return reply(201, { config_id: 1, config_code: "STD-A", version_number: 1, status: "DRAFT", source_template_version_id: 7, created: {}, reused: {} });
      if (route === "/trust-templates") return reply(201, { template: tpl({ id: 9 }), versions: [], validation_errors: [], excluded: { inactive_records: 2, section_level_offerings: 0 } });
      return reply(200, versions[7]);
    }
    if (route === "/schools") return reply(200, { items: [{ id: 5, display_name: "Synthetic School" }, { id: 6, display_name: "Empty School" }], total: 2, limit: 100, offset: 0 });
    if (route === "/schools/5/academic-configs") return reply(200, { items: [{ id: 31, config_code: "CFG", name: "Main structure", version_number: 2, status: "ACTIVE" }], total: 1, limit: 100, offset: 0 });
    if (route === "/schools/6/academic-configs") return reply(200, { items: [], total: 0, limit: 100, offset: 0 });
    if (route === "/trust-templates/product-templates") return reply(200, { items: [{ template_id: 1, template_code: "CBSE", name: "Product starter", board_id: null, version_id: 70, version_number: 1 }] });
    if (route === "/trust-templates") return reply(200, { items: templates, total: templates.length, limit: 20, offset: 0 });
    if (route === "/trust-templates/adoptions") return reply(200, { items: [], total: 0, limit: 20, offset: 0 });
    const m = /^\/trust-templates\/(\d+)$/.exec(route);
    if (m) {
      const t = m[1] === "1" ? product : templates.find((x) => x.id === Number(m[1])) ?? tpl({ id: Number(m[1]) });
      return reply(200, { template: t, versions: [{ ...versions[7], structure: undefined }], validation_errors: [] });
    }
    const v = /^\/trust-templates\/\d+\/versions\/(\d+)$/.exec(route);
    if (v) return reply(200, versions[Number(v[1])]);
    if (/^\/schools\/5\/trust-templates$/.test(route))
      return reply(200, { items: [{ template_id: 4, template_code: "STD", name: "Standard structure", description: null, version_id: 7, version_number: 2, version_label: "Second" }], total: 1, limit: 20, offset: 0 });
    if (/^\/schools\/5\/trust-templates\/adoptions$/.test(route)) return reply(200, { items: [], total: 0, limit: 20, offset: 0 });
    if (/^\/schools\/5$/.test(route)) return reply(200, { id: 5, display_name: "Synthetic School" });
    return reply(404, { code: "NOT_FOUND", message: "no route", details: null });
  });
}

function mount(ui: React.ReactNode, permissions: string[], schoolPerms: string[] = []) {
  const data = createData();
  const me = meFor(data);
  me.memberships[0].tenant_permissions = permissions;
  if (schoolPerms.length) me.memberships[0].school_permissions = { "5": schoolPerms };
  render(
    <SessionContext.Provider value={{ status: { state: "ready", me }, retry: () => {}, signOut: async () => ({ ok: true, data: { status: "signed_out" } }) }}>
      <TrustProvider value={{ trust: data.organizations[0] as Organization, reload: async () => {} }}>{ui}</TrustProvider>
    </SessionContext.Provider>,
  );
}

const MANAGE = ["trust_template.view", "trust_template.manage"];
const VIEW = ["trust_template.view"];
const dlg = () => screen.getByRole("dialog");

beforeEach(() => {
  templates = [tpl()];
  versions = { 7: ver() };
  plan = {
    template_id: 4, template_code: "STD", template_name: "Standard structure", template_version_id: 7, template_version_number: 2,
    origin: "TRUST", can_adopt: true, next_config_version: 1, will_create: { subjects: 3, classes: 2 }, will_reuse: { departments: 1 },
    conflicts: [], validation_errors: [],
  };
  failNext = null;
  stubApi();
});

describe("Catalogue", () => {
  it("shows ownership and lifecycle in words, and offers creation only to managers", async () => {
    mount(<TrustTemplates />, MANAGE);
    expect(await screen.findByText("Standard structure")).toBeTruthy();
    expect(screen.getByText("Trust-created")).toBeTruthy();
    expect(screen.getByText("Published")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Create template" })).toBeTruthy();
  });

  it("gives a view-only user no management actions", async () => {
    mount(<TrustTemplates />, VIEW);
    await screen.findByText("Standard structure");
    expect(screen.queryByRole("button", { name: "Create template" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Open Standard structure" }));
    await screen.findByText("Versions");
    expect(screen.queryByRole("button", { name: /Retire template|Edit details|New draft/ })).toBeNull();
  });

  it("keeps product templates read-only, with copying for managers", async () => {
    mount(<TrustTemplates />, MANAGE);
    await userEvent.click(await screen.findByRole("tab", { name: "Product Templates" }));
    expect(await screen.findByText(/cannot be edited, retired/)).toBeTruthy();
    expect(screen.getByText("Product-provided, read-only")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /View|Edit|Retire/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Copy Product starter" }));
    expect(within(dlg()).getByText(/The product template is not changed/)).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText("Template code"), { target: { value: "CBSE-COPY" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ source_kind: "PRODUCT_COPY", product_version_id: 70 });
  });

  it("validates and creates a blank template as a draft", async () => {
    mount(<TrustTemplates />, MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Create template" }));
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create draft" }));
    expect(within(dlg()).getByText("Enter a template code.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    fireEvent.change(within(dlg()).getByLabelText("Template code"), { target: { value: "NEW-1" } });
    fireEvent.change(within(dlg()).getByLabelText("Name"), { target: { value: "New structure" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ template_code: "NEW-1", source_kind: "BLANK" });
  });
});

describe("School snapshot", () => {
  it("snapshots a chosen School configuration and reports what it left out", async () => {
    mount(<TrustTemplates />, MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Create template" }));
    await userEvent.selectOptions(within(dlg()).getByLabelText("Start from"), "SCHOOL_SNAPSHOT");
    expect(within(dlg()).getByText(/codes only: no people, campuses or transactions/)).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText("Template code"), { target: { value: "SNAP" } });
    fireEvent.change(within(dlg()).getByLabelText("Name"), { target: { value: "Snapshot" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create draft" }));
    expect(within(dlg()).getByText("Choose the School.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await userEvent.selectOptions(within(dlg()).getByLabelText("School", { exact: true }), "6");
    expect(await within(dlg()).findByText(/has no academic configuration to copy/)).toBeTruthy();
    await userEvent.selectOptions(within(dlg()).getByLabelText("School", { exact: true }), "5");
    await within(dlg()).findByRole("option", { name: /Main structure/ });
    await userEvent.selectOptions(within(dlg()).getByLabelText("School configuration"), "31");
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({ source_kind: "SCHOOL_SNAPSHOT", school_id: 5, config_id: 31 });
    expect(await screen.findByText(/The snapshot left out: 2 inactive records/)).toBeTruthy();
  });
});

describe("Versions", () => {
  it("opens a published version read-only, with no way to change it", async () => {
    mount(<TrustTemplates />, MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Open Standard structure" }));
    await userEvent.click(await screen.findByRole("button", { name: "Open version 1" }));
    expect(await screen.findByText(/immutable/)).toBeTruthy();
    expect(screen.getByText("Mathematics")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Save draft|Publish version/ })).toBeNull();
    expect(screen.queryByRole("textbox", { name: /subject 1/ })).toBeNull();
  });

  it("offers a new draft from the published version when none exists", async () => {
    mount(<TrustTemplates />, MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Open Standard structure" }));
    await userEvent.click(await screen.findByRole("button", { name: "New draft version" }));
    expect(within(dlg()).getByText(/published version stays exactly as it is/)).toBeTruthy();
    await userEvent.click(within(dlg()).getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].path).toBe("/trust-templates/4/versions");
    expect(writes[0].body).toMatchObject({ from_version_id: 7 });
  });

  it("edits a draft with structured fields, saves only cleaned content, and shows server findings", async () => {
    versions[7] = ver({ lifecycle: "DRAFT", published_at: null, structure: {}, validation_errors: ["The template is empty."] });
    templates = [tpl({ latest_published_version_id: null, latest_published_version_number: null, has_draft: true })];
    mount(<TrustTemplates />, MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Open Standard structure" }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit version 1" }));
    expect(await screen.findByText("The template is empty.")).toBeTruthy();
    expect(screen.queryByRole("textbox", { name: /json/i })).toBeNull();
    expect(screen.getByRole("button", { name: "Publish version" }).hasAttribute("disabled")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Add subject" }));
    fireEvent.change(screen.getByLabelText("subject 1 Code"), { target: { value: "MATH" } });
    fireEvent.change(screen.getByLabelText("subject 1 Name"), { target: { value: "Mathematics" } });
    expect(screen.getByText("Save the draft before publishing.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Publish version" }).hasAttribute("disabled")).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Save draft" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body.structure).toEqual({ subjects: [{ subject_code: "MATH", name: "Mathematics" }] });
  });

  it("confirms publication, names the version, and shows a refusal without claiming success", async () => {
    versions[7] = ver({ lifecycle: "DRAFT", published_at: null });
    templates = [tpl({ has_draft: true })];
    mount(<TrustTemplates />, MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Open Standard structure" }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit version 1" }));
    await userEvent.click(await screen.findByRole("button", { name: "Publish version" }));
    expect(within(dlg()).getByText(/immutable/)).toBeTruthy();
    expect(within(dlg()).getByText("version 1")).toBeTruthy();
    failNext = { status: 422, message: "Subject MATH needs a name." };
    await userEvent.click(within(dlg()).getByRole("button", { name: "Publish version" }));
    expect(await within(dlg()).findByText("Subject MATH needs a name.")).toBeTruthy();
    expect(screen.queryByText(/is published and can no longer be changed/)).toBeNull();
  });

  it("explains retirement and requires a reason", async () => {
    mount(<TrustTemplates />, MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Open Standard structure" }));
    await userEvent.click(await screen.findByRole("button", { name: "Retire template" }));
    expect(within(dlg()).getByText(/not changed or removed/)).toBeTruthy();
    await userEvent.click(within(dlg()).getByRole("button", { name: "Retire template" }));
    expect(within(dlg()).getByText("Say why this template is being retired.")).toBeTruthy();
    expect(writes).toHaveLength(0);
  });
});

describe("School adoption", () => {
  const SCHOOL_MANAGE = ["academic.view", "academic.manage"];

  it("lists only published templates and gives a view-only user no adopt action", async () => {
    mount(<SchoolTrustTemplates />, [], ["academic.view"]);
    expect(await screen.findByText("Standard structure")).toBeTruthy();
    expect(screen.getByText("Published")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Preview adoption/ })).toBeNull();
    expect(screen.getByText(/Adopting one needs the academic management permission/)).toBeTruthy();
  });

  it("previews first, then confirms and adopts the selected version", async () => {
    mount(<SchoolTrustTemplates />, [], SCHOOL_MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Preview adoption of Standard structure" }));
    expect(within(dlg()).getByText("Synthetic School")).toBeTruthy();
    fireEvent.change(within(dlg()).getByLabelText(/^New configuration code/), { target: { value: "STD-A" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Preview adoption" }));
    expect(await within(dlg()).findByText(/3 subjects, 2 classes/)).toBeTruthy();
    expect(writes.map((w) => w.path)).toEqual(["/schools/5/trust-templates/preview"]);
    await userEvent.click(within(dlg()).getByRole("button", { name: "Adopt template" }));
    const confirm = await screen.findByText(/the School owns them afterwards/);
    expect(confirm).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Adopt into School" }));
    await waitFor(() => expect(writes.some((w) => w.path.endsWith("/adopt"))).toBe(true));
    const adopt = writes.find((w) => w.path.endsWith("/adopt"))!;
    expect(adopt.body).toMatchObject({ template_version_id: 7, config_code: "STD-A" });
  });

  it("shows conflicts in plain words and does not allow adoption", async () => {
    plan = { ...plan, can_adopt: false, conflicts: [{ kind: "SUBJECT", code: "MATH", reason: "EXISTS_DIFFERENT" }] };
    mount(<SchoolTrustTemplates />, [], SCHOOL_MANAGE);
    await userEvent.click(await screen.findByRole("button", { name: "Preview adoption of Standard structure" }));
    fireEvent.change(within(dlg()).getByLabelText(/^New configuration code/), { target: { value: "STD-A" } });
    await userEvent.click(within(dlg()).getByRole("button", { name: "Preview adoption" }));
    expect(await within(dlg()).findByText(/different name or category/)).toBeTruthy();
    expect(within(dlg()).getByText(/Nothing will be changed or merged/)).toBeTruthy();
    expect(within(dlg()).getByRole("button", { name: "Cannot adopt" })).toBeTruthy();
    await userEvent.click(within(dlg()).getByRole("button", { name: "Cannot adopt" }));
    expect(writes.some((w) => w.path.endsWith("/adopt"))).toBe(false);
  });
});
