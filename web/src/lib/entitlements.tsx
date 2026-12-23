"use client";

/**
 * Shared institutional module entitlement hook (RBAC-FE-001 / AC-FE001-48..59).
 *
 * Rules:
 * - Strictly scoped to `(organizationId, schoolId)` and cleared on sign-out or org change.
 * - Strictly independent from user permissions: an entitled module never grants a permission,
 *   and a user permission never implies institutional entitlement.
 * - Distinguishes unresolved/unavailable states (`loading` / `unavailable`) from a confirmed
 *   backend decision (`ready`).
 * - Preserves `EXPIRED` (read-only historical access) as distinct from `RESTRICTED` (blocked).
 */

import { useEffect, useState } from "react";

import { sessionState, type ApiFailure } from "./api/client";
import {
  getInstitutionModuleEntitlements,
  type InstitutionModuleStatus,
  type ModuleEntitlementState,
} from "./api/rbac";

export type EntitlementsState =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "unavailable"; failure: ApiFailure }
  | { state: "ready"; items: InstitutionModuleStatus[]; byCode: Record<string, InstitutionModuleStatus> };

export function useEntitlements(organizationId?: number | null, schoolId?: number | null) {
  const scopeKey = organizationId ? `${organizationId}:${schoolId ?? "tenant"}` : "";
  const [held, setHeld] = useState<{ key: string; value: EntitlementsState }>({
    key: "",
    value: { state: "idle" },
  });

  useEffect(() => {
    const clear = () => setHeld({ key: "", value: { state: "idle" } });
    return sessionState.subscribe(() => {
      if (sessionState.isEnded()) clear();
    });
  }, []);

  useEffect(() => {
    if (!organizationId || sessionState.isEnded()) return;
    let cancelled = false;
    void getInstitutionModuleEntitlements(organizationId, schoolId ?? undefined).then((result) => {
      if (cancelled || sessionState.isEnded()) return;
      if (!result.ok) {
        setHeld({ key: scopeKey, value: { state: "unavailable", failure: result } });
        return;
      }
      const byCode: Record<string, InstitutionModuleStatus> = {};
      for (const item of result.data.items) {
        byCode[item.module_code] = item;
      }
      setHeld({
        key: scopeKey,
        value: { state: "ready", items: result.data.items, byCode },
      });
    });
    return () => {
      cancelled = true;
    };
  }, [organizationId, schoolId, scopeKey]);

  const status: EntitlementsState = !organizationId
    ? { state: "idle" }
    : held.key !== scopeKey
      ? { state: "loading" }
      : held.value;

  const getModule = (moduleCode: string): InstitutionModuleStatus | null =>
    status.state === "ready" ? (status.byCode[moduleCode] ?? null) : null;

  const moduleState = (moduleCode: string): ModuleEntitlementState | "UNKNOWN" =>
    getModule(moduleCode)?.state ?? "UNKNOWN";

  return {
    status,
    getModule,
    moduleState,
    /** Confirmed read allowance (MANDATORY, ACTIVE, or EXPIRED historical read-only). */
    canReadModule: (moduleCode: string) => getModule(moduleCode)?.read_allowed === true,
    /** Confirmed operational write allowance (MANDATORY or ACTIVE only; never EXPIRED/RESTRICTED). */
    canWriteModule: (moduleCode: string) => getModule(moduleCode)?.write_allowed === true,
    /** Explicitly distinguishes normal expiry from RESTRICTED / REVOKED / NEVER_ENTITLED. */
    isReadOnlyExpired: (moduleCode: string) => getModule(moduleCode)?.state === "EXPIRED",
    isRestricted: (moduleCode: string) => getModule(moduleCode)?.state === "RESTRICTED",
  };
}
