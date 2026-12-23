import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { sessionState } from "@/lib/api/client";
import { useEntitlements } from "@/lib/entitlements";

import { mockApi } from "../support/harness";

describe("useEntitlements — RBAC-FE-001-R1 comprehensive state & isolation tests", () => {
  beforeEach(() => {
    sessionState.reset();
  });

  it("handles all 8 backend-supported states independently of user permissions", async () => {
    const api = mockApi();
    const allStates = [
      { module_code: "MOD_MANDATORY", display_name: "Foundation", is_mandatory: true, commercial_package_code: null, state: "MANDATORY", read_allowed: true, write_allowed: true, read_only: false },
      { module_code: "MOD_ACTIVE", display_name: "Student Management", is_mandatory: false, commercial_package_code: "STD", state: "ACTIVE", read_allowed: true, write_allowed: true, read_only: false },
      { module_code: "MOD_SCHEDULED", display_name: "Scheduled Mod", is_mandatory: false, commercial_package_code: "STD", state: "SCHEDULED", read_allowed: false, write_allowed: false, read_only: false },
      { module_code: "MOD_EXPIRED", display_name: "Expired Mod", is_mandatory: false, commercial_package_code: "STD", state: "EXPIRED", read_allowed: true, write_allowed: false, read_only: true },
      { module_code: "MOD_RESTRICTED", display_name: "Restricted Mod", is_mandatory: false, commercial_package_code: "STD", state: "RESTRICTED", read_allowed: false, write_allowed: false, read_only: false },
      { module_code: "MOD_REVOKED", display_name: "Revoked Mod", is_mandatory: false, commercial_package_code: "STD", state: "REVOKED", read_allowed: false, write_allowed: false, read_only: false },
      { module_code: "MOD_NEVER", display_name: "Never Entitled", is_mandatory: false, commercial_package_code: "STD", state: "NEVER_ENTITLED", read_allowed: false, write_allowed: false, read_only: false },
      { module_code: "MOD_UNVERIFIED", display_name: "Time Unverified", is_mandatory: false, commercial_package_code: "STD", state: "TIME_UNVERIFIED", read_allowed: false, write_allowed: false, read_only: false },
    ];
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/module-entitlements")) {
        return new Response(JSON.stringify({ items: allStates, total: allStates.length }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return origFetch(input, init);
    }) as typeof fetch;

    try {
      const { result } = renderHook(() => useEntitlements(9001, 1));
      expect(result.current.status.state).toBe("loading");
      await waitFor(() => expect(result.current.status.state).toBe("ready"));

      // Mandatory & Active: read + write allowed
      expect(result.current.moduleState("MOD_MANDATORY")).toBe("MANDATORY");
      expect(result.current.canReadModule("MOD_MANDATORY")).toBe(true);
      expect(result.current.canWriteModule("MOD_MANDATORY")).toBe(true);
      expect(result.current.moduleState("MOD_ACTIVE")).toBe("ACTIVE");
      expect(result.current.canReadModule("MOD_ACTIVE")).toBe(true);
      expect(result.current.canWriteModule("MOD_ACTIVE")).toBe(true);

      // Expired: historical read-only allowed, writes blocked, NOT restricted
      expect(result.current.moduleState("MOD_EXPIRED")).toBe("EXPIRED");
      expect(result.current.canReadModule("MOD_EXPIRED")).toBe(true);
      expect(result.current.canWriteModule("MOD_EXPIRED")).toBe(false);
      expect(result.current.isReadOnlyExpired("MOD_EXPIRED")).toBe(true);
      expect(result.current.isRestricted("MOD_EXPIRED")).toBe(false);

      // Restricted: distinct from expiry — neither read nor write allowed
      expect(result.current.moduleState("MOD_RESTRICTED")).toBe("RESTRICTED");
      expect(result.current.canReadModule("MOD_RESTRICTED")).toBe(false);
      expect(result.current.canWriteModule("MOD_RESTRICTED")).toBe(false);
      expect(result.current.isRestricted("MOD_RESTRICTED")).toBe(true);
      expect(result.current.isReadOnlyExpired("MOD_RESTRICTED")).toBe(false);

      // Scheduled, Revoked, Never Entitled, Time Unverified: fail closed
      for (const code of ["MOD_SCHEDULED", "MOD_REVOKED", "MOD_NEVER", "MOD_UNVERIFIED"]) {
        expect(result.current.canReadModule(code)).toBe(false);
        expect(result.current.canWriteModule(code)).toBe(false);
      }
      expect(result.current.moduleState("UNKNOWN_MODULE")).toBe("UNKNOWN");
      void api;
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it("distinguishes unavailable entitlement requests from confirmed decisions", async () => {
    const api = mockApi();
    api.fail("GET /organizations/9001/module-entitlements", 503);
    const { result } = renderHook(() => useEntitlements(9001, 1));
    await waitFor(() => expect(result.current.status.state).toBe("unavailable"));
    expect(result.current.moduleState("STUDENT_MANAGEMENT")).toBe("UNKNOWN");
    expect(result.current.canReadModule("STUDENT_MANAGEMENT")).toBe(false);
    expect(result.current.canWriteModule("STUDENT_MANAGEMENT")).toBe(false);
  });

  it("isolates state across organization and school switches without stale reuse", async () => {
    mockApi();
    const seenUrls: string[] = [];
    const origFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/module-entitlements")) {
        seenUrls.push(url);
        const state = url.includes("school_id=2") ? "NEVER_ENTITLED" : url.includes("/9002/") ? "RESTRICTED" : "ACTIVE";
        return new Response(
          JSON.stringify({
            items: [
              {
                module_code: "STUDENT_MANAGEMENT",
                display_name: "Student Management",
                is_mandatory: false,
                commercial_package_code: "STD",
                state,
                read_allowed: state === "ACTIVE",
                write_allowed: state === "ACTIVE",
                read_only: false,
              },
            ],
            total: 1,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return origFetch(input, init);
    }) as typeof fetch;

    try {
      const { result, rerender } = renderHook(
        ({ orgId, schoolId }) => useEntitlements(orgId, schoolId),
        { initialProps: { orgId: 9001, schoolId: 1 } },
      );
      await waitFor(() => expect(result.current.moduleState("STUDENT_MANAGEMENT")).toBe("ACTIVE"));

      // Switch school: old school's ACTIVE state must NOT leak while loading
      rerender({ orgId: 9001, schoolId: 2 });
      expect(result.current.status.state).toBe("loading");
      expect(result.current.canReadModule("STUDENT_MANAGEMENT")).toBe(false);
      await waitFor(() => expect(result.current.moduleState("STUDENT_MANAGEMENT")).toBe("NEVER_ENTITLED"));

      // Switch organization: old org's state must NOT leak
      rerender({ orgId: 9002, schoolId: 1 });
      expect(result.current.status.state).toBe("loading");
      await waitFor(() => expect(result.current.moduleState("STUDENT_MANAGEMENT")).toBe("RESTRICTED"));
      expect(seenUrls.length).toBeGreaterThanOrEqual(3);
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it("clears entitlement state immediately on sign-out", async () => {
    mockApi();
    const { result } = renderHook(() => useEntitlements(9001, 1));
    await waitFor(() => expect(result.current.status.state).toBe("ready"));
    expect(result.current.canReadModule("STUDENT_MANAGEMENT")).toBe(true);

    act(() => {
      sessionState.end();
    });
    expect(result.current.status.state).toBe("loading");
    expect(result.current.canReadModule("STUDENT_MANAGEMENT")).toBe(false);
    expect(result.current.canWriteModule("STUDENT_MANAGEMENT")).toBe(false);
  });

  it("returns idle when no organization is provided", () => {
    const { result } = renderHook(() => useEntitlements(null, null));
    expect(result.current.status.state).toBe("idle");
    expect(result.current.canReadModule("STUDENT_MANAGEMENT")).toBe(false);
  });
});
