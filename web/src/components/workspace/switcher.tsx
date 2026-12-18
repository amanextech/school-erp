"use client";

import { Select } from "@/design-system";
import { sameWorkspace, useWorkspace, workspaceTitle } from "@/lib/workspace";

/**
 * Names the workspace in use and, for people with more than one, switches between them.
 * Only workspaces the server listed appear; one workspace shows its name and no control.
 */
export function WorkspaceSwitcher() {
  const { status, busy, choose } = useWorkspace();
  if (status.state !== "ready") return null;
  const { active, workspaces } = status;
  const kind = active.workspace_type === "SCHOOL" ? "School" : "Trust";
  const label = `${kind} workspace`;

  if (workspaces.length < 2) {
    return (
      <span className="pa-ws" data-testid="workspace-identity" title={workspaceTitle(active)}>
        <span className="pa-ws-kind">{kind}</span>
        <span className="pa-ws-name">{workspaceTitle(active)}</span>
      </span>
    );
  }

  const keyOf = (w: (typeof workspaces)[number]) => `${w.workspace_type}:${w.organization_id}:${w.school_id ?? 0}`;
  const optionLabel = (w: (typeof workspaces)[number]) =>
    w.workspace_type === "SCHOOL" ? `${w.school_name} — ${w.organization_name}` : `${w.organization_name} (Trust-wide)`;

  return (
    <label className="pa-ws" data-testid="workspace-identity">
      <span className="pa-ws-kind" aria-hidden="true">{kind}</span>
      <span className="pa-visually-hidden">{label}, switch workspace</span>
      <Select
        unstyled
        className="pa-ws-select"
        data-testid="workspace-switcher"
        value={keyOf(active)}
        disabled={busy}
        onChange={(e) => {
          const next = workspaces.find((w) => keyOf(w) === e.target.value);
          if (next && !sameWorkspace(next, active)) void choose(next);
        }}
      >
        {(["TRUST", "SCHOOL"] as const).map((type) => {
          const group = workspaces.filter((w) => w.workspace_type === type);
          return group.length ? (
            <optgroup key={type} label={type === "TRUST" ? "Trust workspaces" : "School workspaces"}>
              {group.map((w) => (
                <option key={keyOf(w)} value={keyOf(w)}>
                  {optionLabel(w)}
                </option>
              ))}
            </optgroup>
          ) : null;
        })}
      </Select>
    </label>
  );
}
