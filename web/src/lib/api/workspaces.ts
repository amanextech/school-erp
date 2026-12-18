/**
 * Institutional workspace discovery and selection (docs/FOUNDATION-API-REFERENCE.md,
 * "Workspace Discovery & Context Selection"). The backend decides which workspaces a
 * person may enter and issues the session-bound context; nothing here is inferred.
 */

import { request } from "./client";

export type WorkspaceType = "TRUST" | "SCHOOL";
export type ScopeKind = "TENANT" | "SCHOOL";

export interface Workspace {
  organization_id: number;
  organization_name: string;
  organization_type: string;
  workspace_type: WorkspaceType;
  school_id: number | null;
  school_name: string | null;
  school_code: string | null;
  permissions: string[];
}

export type RecommendedEntry =
  | "EMPTY"
  | "DIRECT_SCHOOL"
  | "SCHOOL_PICKER"
  | "TRUST"
  | "CHOICE"
  | "PLATFORM";

export interface WorkspaceList {
  workspaces: Workspace[];
  recommended_entry: RecommendedEntry;
}

export interface WorkspaceSelection {
  context_token: string;
  organization_id: number;
  scope_type: ScopeKind;
  school_id: number | null;
  expires_at: string;
  permissions: string[];
}

export const listWorkspaces = () => request<WorkspaceList>("GET", "/auth/workspaces");

export const selectWorkspace = (workspace: Pick<Workspace, "organization_id" | "workspace_type" | "school_id">) =>
  request<WorkspaceSelection>("POST", "/auth/workspaces/select", {
    body: {
      organization_id: workspace.organization_id,
      scope_type: workspace.workspace_type === "SCHOOL" ? "SCHOOL" : "TENANT",
      ...(workspace.workspace_type === "SCHOOL" ? { school_id: workspace.school_id } : {}),
    },
  });
