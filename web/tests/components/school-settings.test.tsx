// SCH-014 approval policy rules; SCH-020 institutional policies and precedence; School settings.
import * as policies from "@/lib/api/policies";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { buildSchoolNav } from "@/components/dashboard/school-nav";
import { SchoolSettings } from "@/components/school-settings/school-settings";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import type {
  ApprovalPolicyRule,
  ApprovalRuleResolution,
  EffectivePolicy,
  EffectiveSettings,
  PolicyDefinition,
  PolicyVersion,
  SchoolSetting,
} from "@/lib/api/policies";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const MANAGE = ["policy.view", "policy.manage", "approval_policy.manage", "school.view"];
const VIEW_ONLY = ["policy.view", "school.view"];

const policyDef: PolicyDefinition = {
  id: 1,
  policy_code: "calendar.default_week_start_day",
  name: "Default Academic Week Start Day",
  category: "CALENDAR",
  value_type: "ENUM",
  allowed_scopes: "TRUST_AND_SCHOOL",
  default_overridable: true,
  is_system_mandatory: false,
  default_value_json: { value: "MONDAY" },
  validation_spec_json: { allowed_values: ["MONDAY", "SUNDAY", "SATURDAY"] },
  description: "Default first day of the week.",
  status: "ACTIVE",
};

const trustRule: ApprovalPolicyRule = {
  id: 10,
  organization_id: 9001,
  scope_type: "TENANT",
  school_id: null,
  rule_code: "CAPACITY_PLAN_APPROVAL",
  target_kind: "CAPACITY_PLAN",
  action_code: "APPROVE",
  create_permission: "academic.manage",
  approve_permission: "academic_capacity.approve",
  required_steps: 1,
  allow_delegation: false,
  threshold_json: null,
  validity_hours: 72,
  effective_from: "2026-04-01",
  effective_to: null,
  status: "ACTIVE",
  change_reason: "Mandatory Trust rule",
  is_mandatory: true,
  row_version: 1,
};

const schoolDraftRule: ApprovalPolicyRule = {
  id: 11,
  organization_id: 9001,
  scope_type: "SCHOOL",
  school_id: 17,
  rule_code: "CUSTOM_SCHOOL_RULE",
  target_kind: "CUSTOM_TARGET",
  action_code: "APPROVE",
  create_permission: "school.view",
  approve_permission: "policy.manage",
  required_steps: 1,
  allow_delegation: false,
  threshold_json: null,
  validity_hours: 48,
  effective_from: "2026-05-01",
  effective_to: null,
  status: "DRAFT",
  change_reason: "School draft",
  is_mandatory: false,
  row_version: 1,
};

const policyVersionRow: PolicyVersion = {
  id: 21,
  organization_id: 9001,
  scope_type: "SCHOOL",
  school_id: 17,
  policy_definition_id: 1,
  version_number: 1,
  value_json: { value: "SUNDAY" },
  is_mandatory: false,
  allow_school_override: true,
  legal_jurisdiction: null,
  legal_applicability: null,
  legal_source_ref: null,
  legal_verification_status: null,
  change_reason: "Weekend schedule",
  status: "DRAFT",
  effective_from: "2026-05-01",
  effective_to: null,
  activated_at: null,
  retired_at: null,
  row_version: 1,
};

const schoolSettingRow: SchoolSetting = {
  id: 31,
  organization_id: 9001,
  scope_type: "SCHOOL",
  school_id: 17,
  setting_key: "default_section_capacity",
  value_json: { value: 36 },
  allow_school_override: true,
  effective_from: "2026-04-01",
  effective_to: null,
  status: "ACTIVE",
  change_reason: "Classroom limit",
  row_version: 1,
};

let rules: ApprovalPolicyRule[];
let definitions: PolicyDefinition[];
let versions: PolicyVersion[];
let settingsList: SchoolSetting[];
let ruleResolution: ApprovalRuleResolution;
let effectivePolicy: EffectivePolicy;
let effectiveSettings: EffectiveSettings;
let failNext: { status: number; message: string } | null;
const writes: { method: string; path: string; body: Record<string, unknown> }[] = [];

function stubApi() {
  writes.length = 0;
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    const parsed = new URL(url, "http://localhost");
    const path = parsed.pathname.replace("/api/v1", "");
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {};

    if (method !== "GET") {
      writes.push({ method, path, body });
      if (failNext) {
        const err = failNext;
        failNext = null;
        return new Response(JSON.stringify({ message: err.message, code: "CONFLICT", details: null }), {
          status: err.status,
          headers: { "Content-Type": "application/json" },
        });
      }
    }

    const ok = (data: unknown, status = 200) =>
      new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

    if (path.endsWith("/approval-policy-rules/resolve")) return ok(ruleResolution);
    if (path.endsWith("/approval-policy-rules") && method === "GET") return ok({ items: rules });
    if (path.endsWith("/approval-policy-rules") && method === "POST") {
      const created: ApprovalPolicyRule = {
        ...schoolDraftRule,
        id: 12,
        rule_code: String(body.rule_code),
      };
      rules = [...rules, created];
      return ok(created, 201);
    }
    if (path.includes("/approval-policy-rules/") && path.endsWith("/activate")) {
      const id = Number(path.split("/").at(-2));
      const updated = { ...rules.find((r) => r.id === id)!, status: "ACTIVE", row_version: 2 };
      rules = rules.map((r) => (r.id === id ? updated : r));
      return ok(updated);
    }
    if (path.includes("/approval-policy-rules/") && path.endsWith("/retire")) {
      const id = Number(path.split("/").at(-2));
      const updated = { ...rules.find((r) => r.id === id)!, status: "RETIRED", row_version: 2 };
      rules = rules.map((r) => (r.id === id ? updated : r));
      return ok(updated);
    }

    if (path.endsWith("/policy-definitions")) return ok({ items: definitions });
    if (path.endsWith("/policies/resolve")) return ok(effectivePolicy);
    if (path.endsWith("/policies") && method === "GET") return ok({ items: versions });
    if (path.endsWith("/policies") && method === "POST") {
      const created: PolicyVersion = { ...policyVersionRow, id: 22, version_number: 2 };
      versions = [...versions, created];
      return ok(created, 201);
    }
    if (path.includes("/policies/") && path.endsWith("/activate")) {
      const id = Number(path.split("/").at(-2));
      const updated = { ...versions.find((v) => v.id === id)!, status: "ACTIVE", row_version: 2 };
      versions = versions.map((v) => (v.id === id ? updated : v));
      return ok(updated);
    }
    if (path.includes("/policies/") && path.endsWith("/retire")) {
      const id = Number(path.split("/").at(-2));
      const updated = { ...versions.find((v) => v.id === id)!, status: "RETIRED", row_version: 2 };
      versions = versions.map((v) => (v.id === id ? updated : v));
      return ok(updated);
    }

    if (path.endsWith("/school-settings/resolve")) return ok(effectiveSettings);
    if (path.endsWith("/school-settings") && method === "GET") return ok({ items: settingsList });
    if (path.endsWith("/school-settings") && method === "POST") {
      const created: SchoolSetting = {
        ...schoolSettingRow,
        id: 32,
        setting_key: String(body.setting_key),
        value_json: body.value_json as Record<string, unknown>,
      };
      settingsList = [...settingsList, created];
      return ok(created, 201);
    }
    if (path.includes("/school-settings/") && path.endsWith("/retire")) {
      const id = Number(path.split("/").at(-2));
      const updated = { ...settingsList.find((s) => s.id === id)!, status: "RETIRED", row_version: 2 };
      settingsList = settingsList.map((s) => (s.id === id ? updated : s));
      return ok(updated);
    }

    return ok({});
  });
}

function mount(permissions: string[] = MANAGE, schoolId = 17) {
  const data = createData();
  const trust = data.organizations[0] as Organization;
  const me = meFor(data);
  me.memberships = [
    {
      ...me.memberships[0],
      organization_id: trust.id,
      tenant_permissions: [],
      school_permissions: { [String(schoolId)]: permissions },
    },
  ];
  navigation.params = { trustId: String(trust.id), schoolId: String(schoolId) };
  navigation.pathname = `/trusts/${trust.id}/schools/${schoolId}/settings`;
  return render(
    <SessionContext.Provider
      value={{
        status: { state: "ready", me },
        retry: () => {},
        signOut: async () => ({ ok: true, data: { status: "signed_out" } }),
      }}
    >
      <TrustProvider value={{ trust, reload: async () => {} }}>
        <SchoolSettings />
      </TrustProvider>
    </SessionContext.Provider>,
  );
}

beforeEach(() => {
  rules = [trustRule, schoolDraftRule];
  definitions = [policyDef];
  versions = [policyVersionRow];
  settingsList = [schoolSettingRow];
  ruleResolution = {
    as_of: "2026-12-20",
    governing_tier: "MANDATORY_TRUST",
    governing_rule: trustRule,
    considered: [{ tier: "MANDATORY_TRUST", rule: trustRule }],
  };
  effectivePolicy = {
    policy_code: "calendar.default_week_start_day",
    as_of: "2026-12-20",
    school_id: 17,
    precedence_tier: "TRUST_DEFAULT",
    value_json: { value: "MONDAY" },
    policy_version_id: 19,
    is_overridable: true,
  };
  effectiveSettings = {
    as_of: "2026-12-20",
    school_id: 17,
    settings: {
      default_section_capacity: { value: 36, source: "SCHOOL" },
    },
  };
  failNext = null;
  stubApi();
});

describe("School Settings navigation (AC-S07)", () => {
  it("highlights School Settings and NOT School Profile when on settings route", () => {
    const data = createData();
    const me = meFor(data);
    const membership = {
      ...me.memberships[0],
      organization_id: 9001,
      tenant_permissions: VIEW_ONLY,
      school_permissions: { "17": VIEW_ONLY },
    };
    const nav = buildSchoolNav({
      orgId: 9001,
      membership,
      pathname: "/trusts/9001/schools/17/settings",
      schoolId: 17,
    });
    const allItems = nav.sideSections.flatMap((s) => s.items);
    const settingsItem = allItems.find((i) => i.label === "School Settings");
    const profileItem = allItems.find((i) => i.label === "School Profile");
    expect(settingsItem?.current).toBe(true);
    expect(settingsItem?.href).toBe("/trusts/9001/schools/17/settings");
    expect(profileItem?.current).toBe(false);
  });

  it("hides School Settings when policy.view is missing", () => {
    const data = createData();
    const me = meFor(data);
    const membership = {
      ...me.memberships[0],
      organization_id: 9001,
      tenant_permissions: ["school.view"],
      school_permissions: { "17": ["school.view"] },
    };
    const nav = buildSchoolNav({
      orgId: 9001,
      membership,
      pathname: "/dashboard",
      schoolId: 17,
    });
    const allItems = nav.sideSections.flatMap((s) => s.items);
    expect(allItems.find((i) => i.label === "School Settings")).toBeUndefined();
  });
});

describe("SCH-014 Approval rules tab", () => {
  it("shows inherited mandatory Trust rules as read-only and explains precedence", async () => {
    mount(VIEW_ONLY);
    expect(await screen.findByText("CAPACITY_PLAN_APPROVAL")).toBeTruthy();
    expect(screen.getByText("Mandatory Trust")).toBeTruthy();
    expect(screen.getByText("Inherited (read-only)")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "New School rule" })).toBeNull();
    expect(screen.getByText(/mandatory Trust rule always comes first/i)).toBeTruthy();
    expect(screen.getByText(/A mandatory Trust rule is in force/i)).toBeTruthy();
    expect(screen.queryByText(/unsupported/i)).toBeNull();
  });

  it("filters by scope from the server's answer, which carries both scopes", async () => {
    const user = userEvent.setup();
    mount(MANAGE);
    await screen.findByText("CUSTOM_SCHOOL_RULE");
    await user.selectOptions(screen.getByLabelText("Scope"), "SCHOOL");
    expect(screen.queryByText("CAPACITY_PLAN_APPROVAL")).toBeNull();
    expect(screen.getByText("CUSTOM_SCHOOL_RULE")).toBeTruthy();
  });

  it("creates a delegable capacity rule with supported permissions, and sends nothing while invalid", async () => {
    const user = userEvent.setup();
    mount(MANAGE);
    await screen.findByText("CUSTOM_SCHOOL_RULE");
    await user.click(screen.getByRole("button", { name: "New School rule" }));
    const dialog = within(screen.getByRole("dialog"));
    // Seat capacity approval is the one supported operation: no request type or permission to type.
    expect(dialog.getByText("Seat capacity approval")).toBeTruthy();
    expect(dialog.queryByLabelText(/Target kind|Action code|[Pp]ermission/)).toBeNull();
    await user.click(dialog.getByRole("button", { name: "Create draft rule" }));
    expect(dialog.getByText("Choose the first day of the rule.")).toBeTruthy();
    expect(writes).toHaveLength(0);
    await user.type(dialog.getByLabelText(/Rule code/i), "SEATS");
    await user.type(dialog.getByLabelText(/Effective from/i), "2099-01-01");
    await user.type(dialog.getByLabelText(/Change reason/i), "Cover");
    await user.click(dialog.getByRole("checkbox", { name: /Allow delegation/ }));
    await user.click(dialog.getByRole("button", { name: "Create draft rule" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({
      target_kind: "CAPACITY_PLAN",
      action_code: "APPROVE",
      create_permission: "academic.manage",
      approve_permission: "academic_capacity.approve",
      allow_delegation: true,
      required_steps: 1,
    });
  });

  it("resolves governing rule and displays source and candidates", async () => {
    const user = userEvent.setup();
    mount(MANAGE);
    await screen.findByText("CAPACITY_PLAN_APPROVAL");
    const resolve = vi.spyOn(policies, "resolveApprovalPolicyRule");
    expect(screen.queryByLabelText(/Rule code|Target kind|Action code/)).toBeNull();
    expect(screen.queryByText(/\(optional\)\s*\(optional\)/)).toBeNull();
    await user.type(screen.getByLabelText(/Planned capacity/), "65");
    await user.click(screen.getByRole("button", { name: "Resolve rule" }));
    expect(resolve.mock.calls[0][1]).toMatchObject({
      ruleCode: "*", targetKind: "CAPACITY_PLAN", actionCode: "APPROVE", plannedCapacity: 65,
    });
    expect((await screen.findAllByText("Mandatory Trust rule")).length).toBeGreaterThan(0);
    expect(screen.getByRole("table", { name: "Considered candidate rules" })).toBeTruthy();
  });

  it("preserves entered values when backend refuses a mandatory Trust override", async () => {
    const user = userEvent.setup();
    failNext = { status: 409, message: "A mandatory Trust-level approval rule governs this request type." };
    mount(MANAGE);
    await screen.findByText("CUSTOM_SCHOOL_RULE");
    await user.click(screen.getByRole("button", { name: "New School rule" }));
    const dialog = screen.getByRole("dialog");
    await user.type(within(dialog).getByLabelText(/Rule code/i), "OVERRIDE_ATTEMPT");
    await user.type(within(dialog).getByLabelText(/Effective from/i), "2026-12-25");
    await user.type(within(dialog).getByLabelText(/Change reason/i), "Try override");
    await user.click(within(dialog).getByRole("button", { name: "Create draft rule" }));
    expect(await within(dialog).findByText(/mandatory Trust-level approval rule/i)).toBeTruthy();
    expect((within(dialog).getByLabelText(/Rule code/i) as HTMLInputElement).value).toBe(
      "OVERRIDE_ATTEMPT",
    );
  });
});

describe("SCH-020 Institutional policies and School settings tabs", () => {
  it("displays definitions, version history, enforcement disclosure and resolves effective policy", async () => {
    const user = userEvent.setup();
    mount(MANAGE);
    await user.click(screen.getByRole("tab", { name: "Institutional policies" }));
    expect((await screen.findAllByText("Default Academic Week Start Day")).length).toBeGreaterThan(0);
    expect(
      screen.getByText(/does not automatically enforce downstream operational modules/i),
    ).toBeTruthy();
    await user.selectOptions(
      screen.getByLabelText("Policy to resolve"),
      "calendar.default_week_start_day",
    );
    await user.click(screen.getByRole("button", { name: "Resolve policy" }));
    expect(await screen.findByText("Trust default")).toBeTruthy();
  });

  it("renders typed School settings and resolves effective settings", async () => {
    const user = userEvent.setup();
    mount(MANAGE);
    await user.click(screen.getByRole("tab", { name: "Operational settings" }));
    expect(await screen.findByText("Default Section Capacity")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Resolve settings" }));
    await waitFor(() =>
      expect(screen.getByRole("table", { name: /Effective settings/i })).toBeTruthy(),
    );
  });
});
