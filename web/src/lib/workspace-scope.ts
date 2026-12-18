"use client";

/** Workspace facts the rest of the app reads. Kept apart from the provider so session code can use it. */

import { useSyncExternalStore } from "react";

import type { Membership } from "./api/auth";
import { workspaceContext, type ActiveWorkspaceInfo } from "./api/client";

/** The active context as the API client holds it (public facts only). Null outside a workspace. */
export const useActiveWorkspaceInfo = () =>
  useSyncExternalStore(workspaceContext.subscribe, workspaceContext.current, () => null);

/**
 * Narrow a membership to the workspace the person is in, using the permissions the server
 * reported for that workspace. Trust authority is never read out of School access, and
 * School permissions are not merged into a Trust workspace.
 */
export function scopeMembership(
  membership: Membership,
  info: ActiveWorkspaceInfo | null,
): Membership {
  if (!info || info.organizationId !== membership.organization_id) return membership;
  return info.scopeType === "SCHOOL" && info.schoolId !== null
    ? {
        ...membership,
        tenant_permissions: [],
        school_permissions: { [String(info.schoolId)]: [...info.permissions] },
      }
    : { ...membership, tenant_permissions: [...info.permissions], school_permissions: {} };
}

