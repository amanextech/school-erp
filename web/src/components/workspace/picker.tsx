"use client";

import { Icon } from "@/components/platform/icons";
import { Badge, FailureCallout, Loading, PageHeading, Panel, buttonProps } from "@/components/platform/ui";
import { Button, Notice } from "@/design-system";
import type { Workspace } from "@/lib/api/workspaces";
import { useWorkspace } from "@/lib/workspace";

/** Group the server's workspaces under the institution that owns them, Trust first. */
function byInstitution(workspaces: readonly Workspace[]) {
  const groups = new Map<number, { name: string; items: Workspace[] }>();
  for (const w of workspaces) {
    const group = groups.get(w.organization_id) ?? { name: w.organization_name, items: [] };
    group.items.push(w);
    groups.set(w.organization_id, group);
  }
  return [...groups.entries()].map(([id, group]) => ({
    id,
    ...group,
    items: [...group.items].sort((a, b) => Number(b.workspace_type === "TRUST") - Number(a.workspace_type === "TRUST")),
  }));
}

/**
 * Where an institutional person chooses a workspace. Lists only what GET /auth/workspaces
 * returned; choosing one asks the server for its context before anything is shown.
 */
export function WorkspacePicker() {
  const { status, busy, choose, retry } = useWorkspace();

  if (status.state === "loading" || status.state === "idle") return <Loading label="Finding your workspaces" />;
  if (status.state === "failed") {
    return (
      <div className="mx-auto max-w-2xl space-y-4 p-6" data-testid="workspace-failed">
        <PageHeading title="Choose a workspace" />
        <FailureCallout failure={status.failure} onRetry={retry} />
      </div>
    );
  }
  if (status.state === "empty") {
    return (
      <div className="mx-auto max-w-2xl space-y-4 p-6" data-testid="workspace-empty">
        <PageHeading title="No workspace available" />
        <Notice tone="info">
          Your account has no active Trust or School workspace right now. If you expected access, ask
          an administrator of your institution to check your role.
        </Notice>
      </div>
    );
  }
  if (status.state !== "choose") return null;

  return (
    <div className="mx-auto max-w-3xl space-y-4 p-6" data-testid="workspace-picker">
      <PageHeading
        title="Choose a workspace"
        description="You can work in more than one Trust or School. Pick where you want to work now; you can switch at any time."
      />
      {status.notice && <Notice tone="warning">{status.notice}</Notice>}
      {byInstitution(status.workspaces).map((group) => (
        <Panel key={group.id} title={group.name}>
          <ul className="pa-list" aria-label={`Workspaces in ${group.name}`}>
            {group.items.map((w) => {
              const school = w.workspace_type === "SCHOOL";
              const title = school ? (w.school_name ?? "School") : `${group.name} (Trust-wide)`;
              return (
                <li key={`${w.workspace_type}-${w.school_id ?? "t"}`} className="pa-list-row">
                  <div>
                    <strong>{title}</strong>{" "}
                    <Badge tone={school ? "blue" : "orange"}>{school ? "School" : "Trust"}</Badge>
                    <div className="pa-tiny pa-muted">
                      {school
                        ? `School code ${w.school_code ?? "—"} · in ${group.name}`
                        : "Administer the whole institution"}
                    </div>
                  </div>
                  <Button
                    variant="unstyled"
                    {...buttonProps("primary")}
                    disabled={busy}
                    aria-label={`Work in ${title}`}
                    onClick={() => void choose(w)}
                  >
                    <Icon name="check" size={16} /> Open
                  </Button>
                </li>
              );
            })}
          </ul>
        </Panel>
      ))}
    </div>
  );
}
