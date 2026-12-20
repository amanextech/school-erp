// SCH-031 numbering schemes; SCH-034 bulk master data; SCH-032 academic year rollover.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { buildSchoolNav } from "@/components/dashboard/school-nav";
import { AcademicRollover } from "@/components/school-operations/academic-rollover";
import { BulkMasterData } from "@/components/school-operations/bulk-master-data";
import { SchoolNumberingSchemes } from "@/components/school-operations/numbering-schemes";
import { TrustProvider } from "@/components/trusts/trust-shell";
import type { Organization } from "@/lib/api/organizations";
import { SessionContext } from "@/lib/session";

import { createData, meFor } from "../support/mock-api.mjs";
import { navigation } from "../support/navigation";

vi.mock("next/navigation", async () => (await import("../support/navigation")).nextNavigationMock);

const MANAGE = [
  "school.view",
  "numbering.view",
  "numbering.manage",
  "academic.view",
  "academic.manage",
  "academic_calendar.manage",
  "campus.view",
  "campus.manage",
];
const VIEW_ONLY = ["school.view", "numbering.view", "academic.view", "campus.view"];

function stubApi() {
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const parsed = new URL(url, "http://localhost");
    const path = parsed.pathname.replace("/api/v1", "");
    const method = init?.method ?? "GET";
    const ok = (data: unknown, status = 200) =>
      new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });

    if (path.endsWith("/numbering-schemes") && method === "GET") {
      return ok({
        items: [
          {
            id: 1,
            organization_id: 9001,
            scope_type: "SCHOOL",
            school_id: 17,
            scheme_code: "CERT_STD",
            reference_type: "CERTIFICATE",
            version_number: 1,
            prefix: "CRT",
            suffix: "",
            padding_width: 4,
            start_number: 1,
            format_pattern: "{PREFIX}-{YYYY}-{SEQ}",
            reset_policy: "ACADEMIC_YEAR",
            effective_from: "2026-04-01",
            effective_to: null,
            status: "ACTIVE",
            row_version: 1,
          },
        ],
      });
    }
    if (path.includes("/numbering-schemes/") && path.endsWith("/preview")) {
      return ok({
        scheme_id: 1,
        reset_scope_key: "AY:2026-27",
        next_sequence_number: 1,
        preview_value: "CRT-2026-0001",
      });
    }

    if (path.endsWith("/bulk-master-data/entities")) {
      return ok({
        supported: [
          {
            entity_type: "ACADEMIC_CLASS",
            required_permission: "academic.manage",
            export_permission: "academic.view",
          },
        ],
        unsupported: { STUDENTS: "Use Student Management import" },
        limits: { max_file_bytes: 2097152 },
      });
    }
    if (path.includes("/bulk-master-data/import/preview")) {
      return ok({
        entity_type: "ACADEMIC_CLASS",
        template_version: "1.0",
        duplicate_mode: "FAIL_ON_DUPLICATE",
        file_sha256: "abc",
        total_rows: 2,
        valid_count: 1,
        duplicate_count: 0,
        error_count: 1,
        can_execute: false,
        errors: [{ row_number: 2, field: "class_code", message: "Class code is required." }],
        duplicates: [],
      });
    }

    if (path.endsWith("/academic-years")) {
      return ok({
        items: [
          {
            id: 10,
            organization_id: 9001,
            school_id: 17,
            config_id: 5,
            year_code: "2026-27",
            name: "AY 2026-27",
            starts_on: "2026-04-01",
            ends_on: "2027-03-31",
            status: "ACTIVE",
            row_version: 1,
          },
        ],
      });
    }
    if (path.endsWith("/academic-rollovers/preview")) {
      return ok({
        source_academic_year_id: 10,
        source_config_id: 5,
        destination_year_code: "2027-28",
        destination_config_code: "CFG-2027",
        selected_categories: ["CONFIG_HIERARCHY"],
        can_execute: true,
        conflicts: [],
        warnings: [],
        eligible_counts: { CONFIG_HIERARCHY: 4 },
        skipped_associations: [{ kind: "CAMPUS_ASSOCIATION", reason: "Superseded assignment" }],
        term_mapping_preview: [],
        capacity_inputs_preview: [],
      });
    }

    return ok({});
  });
}

function mount(ui: React.ReactElement, permissions: string[] = MANAGE) {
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
      <TrustProvider value={{ trust, reload: async () => {} }}>{ui}</TrustProvider>
    </SessionContext.Provider>,
  );
}

beforeEach(() => {
  stubApi();
});

describe("Navigation active states (AC-S06)", () => {
  it.each([
    ["/trusts/9001/schools/17/numbering", "Numbering Schemes"],
    ["/trusts/9001/schools/17/bulk-data", "Bulk Master Data"],
    ["/trusts/9001/schools/17/academic-rollover", "Academic Rollover"],
  ])("highlights %s exclusively without highlighting School Profile", (pathname, label) => {
    const data = createData();
    const me = meFor(data);
    const membership = {
      ...me.memberships[0],
      organization_id: 9001,
      tenant_permissions: [],
      school_permissions: { "17": VIEW_ONLY },
    };
    const nav = buildSchoolNav({ orgId: 9001, membership, pathname, schoolId: 17 });
    const items = nav.sideSections.flatMap((s) => s.items);
    expect(items.find((i) => i.label === label)?.current).toBe(true);
    expect(items.find((i) => i.label === "School Profile")?.current).toBe(false);
  });
});

describe("SCH-031 Numbering Schemes", () => {
  it("lists schemes, hides create for view-only, and runs non-consuming preview", async () => {
    const user = userEvent.setup();
    mount(<SchoolNumberingSchemes />, VIEW_ONLY);
    expect(await screen.findByText("CERT_STD")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "New numbering scheme" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Preview" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Run non-consuming preview" }));
    expect(await within(dialog).findByText("CRT-2026-0001")).toBeTruthy();
  });
});

describe("SCH-034 Bulk Master Data", () => {
  it("loads entity catalogue, discloses unsupported entities, and shows row-level dry-run errors", async () => {
    const user = userEvent.setup();
    mount(<BulkMasterData />, MANAGE);
    expect(await screen.findByText("ACADEMIC_CLASS")).toBeTruthy();
    expect(screen.getByText(/STUDENTS/)).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "Select" }));
    const fileInput = screen.getByLabelText("CSV file");
    const file = new File(["class_code\n"], "classes.csv", { type: "text/csv" });
    await user.upload(fileInput, file);
    await user.click(screen.getByRole("button", { name: "Validate (dry run)" }));
    expect(await screen.findByText("Class code is required.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Confirm & execute import" })).toBeNull();
  });
});

describe("SCH-032 Academic Year Rollover", () => {
  it("previews rollover with eligible counts and skipped superseded associations", async () => {
    const user = userEvent.setup();
    mount(<AcademicRollover />, MANAGE);
    expect(await screen.findByLabelText("Source academic year")).toBeTruthy();
    await user.selectOptions(screen.getByLabelText("Source academic year"), "10");
    await user.type(screen.getByLabelText("Destination year code"), "2027-28");
    await user.type(screen.getByLabelText("Destination year name"), "AY 2027-28");
    await user.type(screen.getByLabelText("Destination start date (IST)"), "2027-04-01");
    await user.type(screen.getByLabelText("Destination end date (IST)"), "2028-03-31");
    await user.type(screen.getByLabelText("Destination config code"), "CFG-2027");
    await user.type(screen.getByLabelText("Destination config name"), "Config 2027");
    await user.click(screen.getByRole("button", { name: "Preview rollover" }));
    expect(await screen.findByText("Superseded assignment")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Confirm & execute rollover" })).toBeTruthy();
  });
});
