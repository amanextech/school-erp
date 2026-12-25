"use client";

/**
 * What one person can do, exactly as the server calculated it (RBAC-015). Nothing here
 * combines sources or decides access: it only lays out and filters the server's answer.
 */

import { useState } from "react";

import { ResourceView } from "@/components/api-states";
import { areaLabel, operationLabel, permissionMarks } from "@/components/trusts/role-permissions";
import { Badge, Checkbox, EmptyState, FormField, Input, Notice, Select } from "@/design-system";
import { listPermissions, type Permission, type Role, type RoleAssignment } from "@/lib/api/organizations";
import { effectiveAccessInventory, type EffectiveAccessInventory } from "@/lib/api/rbac";
import { messageForCode } from "@/lib/api/messages";
import { formatDate } from "@/lib/format";
import { useResource } from "@/lib/use-resource";

type Item = EffectiveAccessInventory["items"][number];
type SchoolNames = Map<number, string>;

const hasSource = (item: Item) =>
  item.role_sources.length + item.allow_overrides.length + item.deny_overrides.length + item.delegations.length > 0;

function outcome(item: Item): { key: string; label: string; tone: "green" | "red" | "amber" | "grey" } {
  if (item.entitlement?.availability === "BLOCKED") return { key: "unavailable", label: "Module unavailable", tone: "amber" };
  if (item.allowed && item.record_restricted) return { key: "restricted", label: "Allowed with record restriction", tone: "amber" };
  if (item.allowed) return { key: "effective", label: "Allowed", tone: "green" };
  if (item.deny_overrides.length) return { key: "restricted", label: "Restricted", tone: "red" };
  // In the Whole Trust answer a School-only grant is not "allowed" Trust-wide: name it as such.
  if (item.school_ids.length) return { key: "effective", label: "Allowed in named Schools", tone: "green" };
  return { key: "none", label: "Not allowed", tone: "grey" };
}

const code = (value: string) => messageForCode(value) ?? value.toLowerCase().replaceAll("_", " ");

export function EffectiveAccessView({
  organizationId,
  membershipId,
  schoolId,
  schools,
  assignments,
  roles,
  version,
}: {
  organizationId: number;
  membershipId: number;
  schoolId?: number;
  schools: SchoolNames;
  assignments: RoleAssignment[];
  roles: Role[];
  /** Changes after a successful change to this person, so the answer is asked for again. */
  version: number;
}) {
  const [search, setSearch] = useState("");
  const [state, setState] = useState("all");
  const [sensitiveOnly, setSensitiveOnly] = useState(false);

  const data = useResource(async () => {
    const [inventory, permissions] = await Promise.all([
      effectiveAccessInventory(organizationId, membershipId, schoolId),
      listPermissions(organizationId, schoolId),
    ]);
    if (!inventory.ok) return inventory;
    if (!permissions.ok) return permissions;
    return { ok: true as const, data: { inventory: inventory.data, permissions: permissions.data } };
  }, `effective-${organizationId}-${membershipId}-${schoolId ?? "trust"}-${version}`);

  const schoolName = (id: number | null) => (id === null ? "Whole Trust" : (schools.get(id) ?? `School ${id}`));
  const roleName = (assignmentId: number) => {
    const assignment = assignments.find((a) => a.id === assignmentId);
    return roles.find((r) => r.id === assignment?.role_id)?.display_name ?? `assignment #${assignmentId}`;
  };
  const until = (end: string | null) => (end ? `, until ${formatDate(end)}` : "");

  return (
    <ResourceView resource={data.resource} onRetry={data.retry} label="Loading effective access">
      {({ inventory, permissions }) => {
        const byCode = new Map(permissions.map((p: Permission) => [p.code, p]));
        const term = search.trim().toLowerCase();
        const shown = inventory.items.filter((item) => {
          const permission = byCode.get(item.permission_code);
          if (!hasSource(item) && !item.allowed && !item.school_ids.length) return false;
          if (state !== "all" && outcome(item).key !== state) return false;
          if (sensitiveOnly && !permission?.sensitive_data) return false;
          return !term || `${item.permission_code} ${permission?.description ?? ""}`.toLowerCase().includes(term);
        });
        const areas = new Map<string, Item[]>();
        for (const item of shown) {
          const area = areaLabel(byCode.get(item.permission_code)?.resource ?? item.permission_code.split(".")[0]);
          areas.set(area, [...(areas.get(area) ?? []), item]);
        }
        const administers = inventory.items.filter(
          (i) => (i.allowed || i.school_ids.length > 0) && byCode.get(i.permission_code)?.access_administration,
        );
        return (
          <div className="space-y-4">
            <Notice>
              {administers.length > 0
                ? `Granting authority: this person holds ${administers.map((i) => i.permission_code).join(", ")}. Holding any other permission does not let them give it to others.`
                : "No granting authority: this person’s permissions are for their own work and cannot be given to others."}
            </Notice>
            <div className="grid gap-3 md:grid-cols-2">
              <FormField label="Search effective access">
                {(props) => <Input {...props} type="search" value={search} onChange={(e) => setSearch(e.target.value)} />}
              </FormField>
              <FormField label="Outcome">
                {(props) => (
                  <Select {...props} value={state} onChange={(e) => setState(e.target.value)}>
                    <option value="all">All outcomes</option>
                    <option value="effective">Allowed</option>
                    <option value="restricted">Restricted</option>
                    <option value="unavailable">Module unavailable</option>
                    <option value="none">Not allowed</option>
                  </Select>
                )}
              </FormField>
            </div>
            <Checkbox checked={sensitiveOnly} onChange={(e) => setSensitiveOnly(e.target.checked)}>
              Sensitive permissions only
            </Checkbox>
            <p className="text-xs text-secondary" role="status">
              Showing {shown.length} permissions that have a source. Expired sources appear in the role and personal lists.
            </p>
            {shown.length === 0 && <EmptyState title="No matching access" />}
            {[...areas].sort(([a], [b]) => a.localeCompare(b)).map(([area, items]) => (
              <section key={area} aria-label={area}>
                <h3 className="mb-1 text-sm font-semibold text-primary">{area}</h3>
                <ul className="space-y-2">
                  {items.map((item) => {
                    const permission = byCode.get(item.permission_code);
                    const result = outcome(item);
                    return (
                      <li key={item.permission_code} className="rounded-card border border-line bg-surface p-3 text-sm">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium text-heading">{permission?.description ?? item.permission_code}</span>
                          <Badge tone={result.tone}>{result.label}</Badge>
                          {permission &&
                            permissionMarks(permission).map((mark) => (
                              <Badge key={mark.label} tone={mark.tone}>
                                {mark.label}
                              </Badge>
                            ))}
                        </div>
                        <p className="text-xs text-secondary">
                          {permission ? `${operationLabel(permission.action)} · ` : ""}
                          {item.permission_code} ·{" "}
                          {item.authority_level === "TRUST"
                            ? "Whole Trust"
                            : schoolId !== undefined
                              ? // Asked for one School: the answer is about that School.
                                schoolName(schoolId)
                            : item.school_ids.length
                              ? item.school_ids.map(schoolName).join(", ")
                              : "No scope"}
                        </p>
                        <ul className="mt-1 list-inside list-disc">
                          {item.role_sources.map((s) => (
                            <li key={`r${s.assignment_id}`}>
                              Role: {roleName(s.assignment_id)} ({schoolName(s.school_id)}
                              {until(s.ends_at)})
                            </li>
                          ))}
                          {item.allow_overrides.map((s) => (
                            <li key={`a${s.override_id}`}>
                              Personal addition ({schoolName(s.school_id)}
                              {until(s.ends_at)}){s.reason ? `: ${s.reason}` : ""}
                            </li>
                          ))}
                          {item.deny_overrides.map((s) => (
                            <li key={`d${s.override_id}`} className="text-danger">
                              Personal restriction ({schoolName(s.school_id)}
                              {until(s.ends_at)}){s.reason ? `: ${s.reason}` : ""}
                            </li>
                          ))}
                          {item.delegations.map((s) => (
                            <li key={`g${s.delegation_id}`}>
                              Delegation ({schoolName(s.school_id)}
                              {until(s.ends_at)})
                            </li>
                          ))}
                        </ul>
                        {!item.allowed && item.school_ids.length > 0 && (
                          <p className="text-xs text-secondary">Choose a School above to see where this comes from.</p>
                        )}
                        {item.blocked_reasons.length > 0 && (!item.school_ids.length || item.allowed) && (
                          <p className="text-xs text-secondary">Blocked: {item.blocked_reasons.map(code).join("; ")}</p>
                        )}
                        {item.allowed && !item.independent_allowed && (
                          <p className="text-xs text-secondary">Held only through a delegation; it cannot be passed on.</p>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
            {inventory.resource_authority.length > 0 && (
              <section aria-label="Record-level permissions">
                <h3 className="text-sm font-semibold text-primary">Record-level permissions</h3>
                <ul className="list-inside list-disc text-sm">
                  {inventory.resource_authority.map((r, i) => (
                    <li key={i}>
                      {r.effect === "DENY" ? "Restricted" : "Allowed"}: {r.permission_code} on {code(r.scope_type)} #{r.resource_id} (
                      {schoolName(r.school_id)})
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {inventory.approval_delegations.length > 0 && (
              <section aria-label="Approval delegations">
                <h3 className="text-sm font-semibold text-primary">Approval delegations</h3>
                <ul className="list-inside list-disc text-sm">
                  {inventory.approval_delegations.map((d) => (
                    <li key={d.delegation_id}>
                      {d.permission_code} ({schoolName(d.school_id)}): {code(d.effective_state)}
                      {d.ineffective_reason ? ` — ${code(d.ineffective_reason)}` : ""}
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {inventory.conditional_authority.length > 0 && (
              <section aria-label="Conditional authority">
                <h3 className="text-sm font-semibold text-primary">Conditional authority</h3>
                <ul className="list-inside list-disc text-sm">
                  {inventory.conditional_authority.map((c, i) => (
                    <li key={i}>
                      {c.permission_code}, campus #{c.campus_id}: {c.condition}
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </div>
        );
      }}
    </ResourceView>
  );
}
